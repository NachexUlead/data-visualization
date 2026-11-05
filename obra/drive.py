"""Public Drive references, fetched on demand into bounded memory, never image files."""
import hashlib
import http.client
import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import PurePosixPath

from .inventory import EXTENSIONS, capture_date, capture_time
from .storage import now, read_json, source_identity, source_key, write_json

_observation_lock = threading.Lock()


class DriveError(ValueError):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def valid_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{10,200}", value):
        raise ValueError("Identificador de Drive no válido.")
    return value


def folder_id_from_url(value):
    """Accept a folder reference, never credentials or a user-selected fetch host."""
    message = "OBRA_DRIVE_FOLDER_URL debe ser un enlace HTTPS de carpeta en drive.google.com."
    try:
        url = urllib.parse.urlsplit(value)
        if url.scheme != "https" or url.hostname != "drive.google.com" or url.username or url.password or url.port:
            raise ValueError(message)
        match = re.fullmatch(r"/drive/(?:u/[0-9]+/)?folders/([A-Za-z0-9_-]{10,200})/?", url.path)
        if not match:
            raise ValueError(message)
        # Query/fragment parameters are not needed or retained in configuration.
        return valid_id(match.group(1))
    except ValueError:
        raise ValueError(message) from None


def index_references(c, manifest):
    """Index an explicit metadata-only selection. Never pretend it is a full Drive scan."""
    if c.get("source_type") != "drive_public":
        raise ValueError("Este comando requiere una fuente drive_public.")
    folder_id = valid_id(manifest.get("folder_id"))
    if folder_id != c["drive_folder_id"]:
        raise ValueError("El catálogo pertenece a otra carpeta de Drive.")
    items = manifest.get("files", [])
    if not isinstance(items, list) or not 1 <= len(items) <= 1000:
        raise ValueError("Importa entre 1 y 1000 referencias explícitas por catálogo.")
    entries, ids, paths = [], set(), Counter()
    observed = manifest.get("observed_at")
    if not observed or datetime.fromisoformat(observed).tzinfo is None:
        raise ValueError("El catálogo debe indicar observed_at con zona horaria.")
    for item in items:
        file_id = valid_id(item.get("id"))
        parent_id = valid_id(item.get("parent_id"))
        name = item.get("name", "")
        folder = item.get("folder", "")
        path = PurePosixPath(folder) / name
        if not name or '/' in name or '\\' in name or path.is_absolute() or '..' in path.parts or '\\' in folder:
            raise ValueError("Nombre o ruta de referencia no válido.")
        if file_id in ids:
            raise ValueError("El catálogo repite un identificador de fotografía.")
        ids.add(file_id)
        if path.suffix.lower() not in EXTENSIONS or not item.get("mime_type", "").startswith("image/"):
            raise ValueError("Las referencias deben corresponder a fotografías.")
        size = int(item["size_bytes"])
        if size <= 0:
            raise ValueError("Tamaño de fotografía no válido.")
        modified = item.get("modified_time")
        if not modified or datetime.fromisoformat(modified).tzinfo is None:
            raise ValueError("Falta la modificación remota con zona horaria.")
        revision = {"id": file_id, "size": size, "modified": modified, "parent": parent_id}
        reference_key = "drive-" + hashlib.sha256(json.dumps(revision, sort_keys=True).encode()).hexdigest()
        captured, method = capture_time(name, c["capture_timezone"], c.get("filename_format"))
        date = capture_date(name, captured)
        paths[path.as_posix()] += 1
        entries.append({"id": "drive-"+file_id, "path": path.as_posix(), "size_bytes": size,
                        "sha256": None, "source_key": reference_key, "source_type": "drive_public",
                        "drive_id": file_id, "drive_parent_id": parent_id, "drive_modified_at": modified,
                        "mime_type": item["mime_type"], "captured_at": captured, "captured_date": date,
                        "capture_method": method, "capture_precision": "second" if captured else "day" if date else "unknown",
                        "folder_hint": folder or ".", "view_id": None})
    entries.sort(key=lambda e: (e["captured_at"] or "~", e["path"], e["id"]))
    controls = [{"path": item["name"], "drive_id": valid_id(item["id"]), "status": "not_compared",
                 "scope_note": "Control localizado en Drive. No se ha comparado contra esta selección parcial."}
                for item in manifest.get("controls", [])]
    result = {"schema_version": 2, "status": "ready", "source_type": "drive_public", "source_root": source_identity(c),
              "source_name": manifest.get("folder_name", "Google Drive"), "catalog_observed_at": observed,
              "source_url": f"https://drive.google.com/drive/folders/{folder_id}",
              "processed_at": now(), "capture_timezone_assumed": c["capture_timezone"],
              "gap_threshold_minutes": c["gap_minutes"], "scope": "partial_selection",
              "scope_note": "Selección parcial de referencias de Drive. Las fotos se leen al abrirlas; el catálogo no se sincroniza automáticamente.",
              "hash_status": "not_computed_during_index", "entries": entries, "duplicates": [], "gaps": [],
              "controls": controls, "auxiliary_files": manifest.get("controls", []), "errors": [], "skipped_symlinks": [],
              "repeated_paths": [p for p, n in paths.items() if n > 1],
              "summary": {"images": len(entries), "bytes": sum(e["size_bytes"] for e in entries),
                          "undated": sum(e["captured_at"] is None for e in entries),
                          "folders": len({e["folder_hint"] for e in entries}), "duplicate_groups": None, "gaps": None}}
    write_json(c["out"] / "inventory.json", result)
    return result


def read_image(c, entry):
    """Read a catalogued, public image into RAM and record only its checksum."""
    if c.get("source_type") != "drive_public" or entry.get("source_type") != "drive_public":
        raise ValueError("La referencia no pertenece a la fuente activa.")
    file_id = valid_id(entry.get("drive_id"))
    limit = c.get("remote_max_bytes", 20971520)
    if entry["size_bytes"] > limit:
        raise DriveError("La fotografía supera el límite configurado para lectura en memoria.", 413)
    url = "https://drive.google.com/uc?" + urllib.parse.urlencode({"export": "download", "id": file_id})
    request = urllib.request.Request(url, headers={"Accept-Encoding": "identity", "User-Agent": "ObraEnElTiempo/0.1"})
    try:
        with urllib.request.urlopen(request, timeout=c.get("remote_timeout_seconds", 20)) as response:
            if int(response.headers.get("Content-Length", "0")) > limit:
                raise DriveError("La fotografía supera el límite de lectura en memoria.", 413)
            mime = response.headers.get_content_type()
            if not mime.startswith("image/"):
                raise DriveError("Drive no entregó una imagen. Revisa el acceso de lectura a la fotografía.")
            payload = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        message = "Drive rechazó el acceso a la fotografía. Verifica sus permisos de lectura." if exc.code in {401,403,404} else "Drive no pudo entregar la fotografía. Intenta de nuevo más tarde."
        raise DriveError(message) from exc
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
        raise DriveError("No se pudo conectar con Drive para leer la fotografía.", 503) from exc
    if len(payload) > limit:
        raise DriveError("La fotografía supera el límite de lectura en memoria.", 413)
    if len(payload) != entry["size_bytes"]:
        raise DriveError("La fotografía cambió de tamaño en Drive. Actualiza las referencias antes de continuar.", 409)
    sha = hashlib.sha256(payload).hexdigest()
    observation = c["out"] / "remote-observations" / f"{source_key(entry)}.json"
    with _observation_lock:
        previous = read_json(observation)
        if previous and previous["sha256"] != sha:
            raise DriveError("La fotografía cambió en Drive. Actualiza el catálogo y revisa las anotaciones.", 409)
        if not previous:
            write_json(observation, {"drive_id": file_id, "source_key": source_key(entry), "sha256": sha,
                                     "verified_at": now(), "size_bytes": len(payload)})
    return payload, mime, sha
