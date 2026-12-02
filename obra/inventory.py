import csv
import hashlib
import io
import os
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .storage import digest, now, read_json, write_json

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}


def capture_time(path, zone, fmt=None):
    stem = Path(path).stem
    if fmt:
        try:
            value = datetime.strptime(stem, fmt)
            return value.replace(tzinfo=ZoneInfo(zone)).isoformat(), "configured_filename_format"
        except ValueError:
            return None, "unrecognized"
    # Date only is deliberately not promoted to a midnight capture.
    pattern = r"(?<!\d)(20\d{2})[-_]?([01]\d)[-_]?([0-3]\d)[T _-]+([0-2]\d)[:_-]?([0-5]\d)[:_-]?([0-5]\d)(?!\d)"
    compact = r"(?<!\d)(20\d{2})([01]\d)([0-3]\d)([0-2]\d)([0-5]\d)([0-5]\d)(?!\d)"
    matches = list(re.finditer(pattern, stem)) + list(re.finditer(compact, stem))
    values = set()
    for m in matches:
        try:
            values.add(datetime(*map(int, m.groups()), tzinfo=ZoneInfo(zone)).isoformat())
        except ValueError:
            pass
    return (next(iter(values)), "filename_assumed_timezone") if len(values) == 1 else (None, "ambiguous_or_unrecognized")


def exif_time(path, zone):
    """Fecha y hora de toma guardadas por la cámara (EXIF), para fotos cuyo nombre no la trae."""
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)
    except (OSError, UnidentifiedImageError, ValueError, SyntaxError):
        return None, "unrecognized"
    try:
        value = datetime.strptime(str(raw).strip().strip("\x00"), "%Y:%m:%d %H:%M:%S")
    except (TypeError, ValueError):
        return None, "unrecognized"
    return value.replace(tzinfo=ZoneInfo(zone)).isoformat(), "exif_assumed_timezone"


def capture_date(path, captured_at):
    if captured_at:
        return captured_at[:10]
    values = set()
    for m in re.finditer(r"(?<!\d)(20\d{2})[-_]?([01]\d)[-_]?([0-3]\d)(?!\d)", Path(path).stem):
        try:
            values.add(datetime(*map(int, m.groups())).date().isoformat())
        except ValueError:
            pass
    return next(iter(values)) if len(values) == 1 else None


def reconcile(path, root, entries, column=None):
    text = path.read_text(encoding="utf-8-sig")
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    headers = reader.fieldnames or []
    aliases = {"path", "ruta", "archivo", "filename", "file", "imagen", "nombre", "nombre_archivo"}
    col = column if column in headers else next((h for h in headers if h.strip().lower() in aliases), None)
    by_name = defaultdict(list)
    present = {e["path"] for e in entries}
    for item in present:
        by_name[Path(item).name].append(item)
    records, matched = [], set()
    base = path.parent.relative_to(root)
    for number, row in enumerate(reader, 2):
        raw = (row.get(col) or "").strip().replace("\\", "/") if col else ""
        candidate = raw.removeprefix("./")
        local = (base / candidate).as_posix()
        exact = list(dict.fromkeys(p for p in (candidate, local) if p in present))
        options = exact or (by_name.get(Path(candidate).name, []) if candidate else [])
        status = "unresolved" if not raw else "present" if len(options) == 1 else "ambiguous" if options else "missing"
        if status == "present":
            matched.add(options[0])
        records.append({"row": number, "value": raw, "status": status, "matches": options})
    return {"path": path.relative_to(root).as_posix(), "column": col, "headers": headers,
            "records": records, "counts": dict(Counter(r["status"] for r in records)),
            "repeated_values": [v for v, n in Counter(r["value"] for r in records if r["value"]).items() if n > 1],
            "files_not_listed": sorted(present - matched),
            "scope_note": "Comparación contra toda la fuente; archivos no listados no implican un error si el control cubre solo una parte."}


def scan(c, rehash=False, progress=None):
    """Recorre la fuente. ``progress(fotos_leidas)`` se llama cada tanto, si se pasa."""
    root, out = c["root"], c["out"]
    ZoneInfo(c["capture_timezone"])
    if c["gap_minutes"] <= 0:
        raise ValueError("gap_minutes debe ser positivo.")
    previous = read_json(out / "inventory.json", {})
    cached = {e["path"]: e for e in previous.get("entries", [])} if previous.get("source_root") == str(root) else {}
    entries, controls, auxiliary, errors, skipped = [], [], [], [], []
    def onerror(exc):
        errors.append({"path": str(exc.filename), "error": str(exc)})
    for parent, dirs, files in os.walk(root, followlinks=False, onerror=onerror):
        for name in list(dirs):
            p = Path(parent) / name
            if p.is_symlink():
                skipped.append(p.relative_to(root).as_posix())
                dirs.remove(name)
        dirs.sort()
        for name in sorted(files):
            p = Path(parent) / name
            rel = p.relative_to(root).as_posix()
            if p.is_symlink():
                skipped.append(rel)
                continue
            if p.suffix.lower() not in EXTENSIONS:
                auxiliary.append({"path": rel, "size_bytes": p.stat().st_size})
                if p.name.lower() == "control.csv":
                    controls.append(p)
                continue
            try:
                st = p.stat()
                old = cached.get(rel, {})
                unchanged = old.get("size_bytes") == st.st_size and old.get("mtime_ns") == st.st_mtime_ns
                sha = old["sha256"] if unchanged and not rehash else digest(p)
                captured, method = capture_time(p, c["capture_timezone"], c.get("filename_format"))
                if not captured and c.get("exif_dates"):
                    # Obras nuevas: si el nombre no trae la hora, se usa la de la cámara (EXIF).
                    exif, exif_method = exif_time(p, c["capture_timezone"])
                    if exif:
                        captured, method = exif, exif_method
                date = capture_date(p, captured)
                entries.append({"id": hashlib.sha256(rel.encode()).hexdigest()[:24], "path": rel,
                                "size_bytes": st.st_size, "mtime_ns": st.st_mtime_ns, "sha256": sha,
                                "captured_at": captured, "capture_method": method,
                                "captured_date": date, "capture_precision": "second" if captured else "day" if date else "unknown",
                                "folder_hint": p.parent.relative_to(root).as_posix(), "view_id": None})
            except (OSError, KeyError) as exc:
                errors.append({"path": rel, "error": str(exc)})
            if progress and len(entries) % 25 == 0:
                progress(len(entries))
    entries.sort(key=lambda e: (e["captured_at"] or (e["captured_date"] + "T~" if e["captured_date"] else "~"), e["path"]))
    hashes, groups = defaultdict(list), defaultdict(list)
    for e in entries:
        hashes[e["sha256"]].append(e["path"])
        if e["captured_at"]:
            groups[e["folder_hint"]].append(e)
    gaps = []
    for folder, items in sorted(groups.items()):
        for a, b in zip(items, items[1:]):
            seconds = (datetime.fromisoformat(b["captured_at"]) - datetime.fromisoformat(a["captured_at"])).total_seconds()
            if seconds > c["gap_minutes"] * 60:
                gaps.append({"folder_hint": folder, "from": a["id"], "to": b["id"], "seconds": seconds,
                             "start": a["captured_at"], "end": b["captured_at"], "camera_verified": False})
    comparisons = []
    for p in controls:
        try:
            comparisons.append(reconcile(p, root, entries, c.get("control_path_column")))
        except (OSError, UnicodeError, csv.Error) as exc:
            errors.append({"path": p.relative_to(root).as_posix(), "error": str(exc)})
    result = {"schema_version": 1, "status": "ready", "source_root": str(root), "processed_at": now(),
              "capture_timezone_assumed": c["capture_timezone"], "gap_threshold_minutes": c["gap_minutes"],
              "entries": entries, "duplicates": [v for v in hashes.values() if len(v) > 1], "gaps": gaps,
              "controls": comparisons, "auxiliary_files": auxiliary, "errors": errors, "skipped_symlinks": skipped,
              "summary": {"images": len(entries), "bytes": sum(e["size_bytes"] for e in entries),
                          "undated": sum(e["captured_at"] is None for e in entries), "folders": len({e["folder_hint"] for e in entries}),
                          "duplicate_groups": sum(len(v) > 1 for v in hashes.values()), "gaps": len(gaps)}}
    write_json(out / "inventory.json", result)
    return result
