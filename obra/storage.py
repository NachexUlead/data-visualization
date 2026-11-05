import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_CONFIG = {"images_root": None, "output_dir": "data", "capture_timezone": "America/Costa_Rica",
                  "filename_format": None, "gap_minutes": 120, "control_path_column": None,
                  "source_type": "local", "drive_folder_id": None, "remote_max_bytes": 20971520,
                  "remote_timeout_seconds": 20}


def now():
    return datetime.now(timezone.utc).isoformat()


def read_json(path, default=None):
    return json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).exists() else default


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def settings(path="config.local.json", require_source=False):
    path = Path(path).resolve()
    c = {**DEFAULT_CONFIG, **read_json(path, {})}
    out = (path.parent / c.get("output_dir", "data")).resolve()
    root = Path(c["images_root"]).expanduser().resolve() if c.get("images_root") else None
    if root and (out == root or out.is_relative_to(root) or root.is_relative_to(out)):
        raise ValueError("La fuente y la carpeta de resultados deben ser independientes y no contenerse.")
    if c["source_type"] not in {"local", "drive_public"}:
        raise ValueError("source_type debe ser local o drive_public.")
    if c["source_type"] == "drive_public":
        from .drive import folder_id_from_url, valid_id
        folder_url = os.environ.get("OBRA_DRIVE_FOLDER_URL", "").strip()
        if folder_url:
            c["drive_folder_id"] = folder_id_from_url(folder_url)
        if not c.get("drive_folder_id"):
            raise ValueError("Configura OBRA_DRIVE_FOLDER_URL con el enlace de la carpeta de Drive.")
        valid_id(c["drive_folder_id"])
        if root:
            raise ValueError("La fuente Drive no utiliza images_root.")
        if not 1 <= c["remote_max_bytes"] <= 100 * 1024 * 1024 or not 1 <= c["remote_timeout_seconds"] <= 60:
            raise ValueError("Límites de lectura remota no válidos.")
    if require_source and c["source_type"] == "local" and (not root or not root.is_dir()):
        raise ValueError("Configura images_root con una carpeta local existente.")
    return {**c, "root": root, "out": out}


def source_identity(c):
    return f"drive:{c['drive_folder_id']}" if c.get("source_type") == "drive_public" else str(c["root"])


def source_key(entry):
    return entry.get("source_key") or entry["sha256"]


def annotation_matches(annotation, entry):
    return (annotation.get("source_key") or annotation.get("source_sha256")) == source_key(entry)


def source_file(c, entry):
    if not c["root"]:
        raise ValueError("Falta la ruta de fotografías.")
    p = (c["root"] / entry["path"]).resolve()
    if not p.is_relative_to(c["root"]) or not p.is_file():
        raise ValueError("Archivo ausente o fuera de la fuente.")
    stat = p.stat()
    if stat.st_size != entry["size_bytes"] or stat.st_mtime_ns != entry["mtime_ns"]:
        raise ValueError("El archivo cambió; vuelve a ejecutar el inventario.")
    return p
