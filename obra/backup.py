"""Respaldo y restauración de la carpeta de resultados (/data en Docker).

El respaldo es un .tar.gz con los archivos bajo ``data/`` y un ``manifest.json`` al final con el tamaño y el
SHA-256 de cada archivo. Se dejan fuera las fotos y los pesos: cualquier imagen o video, las vistas previas
(``previews/``), la configuración de Ultralytics y archivos de modelos. Todo eso se regenera o vive en Drive.

La restauración primero comprueba todo el archivo en una carpeta temporal dentro del destino y solo después
mueve los archivos a su lugar. Nunca borra archivos que no estén en el respaldo.
"""
import hashlib
import io
import json
import os
import shutil
import tarfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

FORMAT = "obra-respaldo"
VERSION = 1
MANIFEST = "manifest.json"
PREFIX = "data"
STAGING_PREFIX = ".restaurando-"
ASIDE_PREFIX = ".antes-de-restaurar-"
SKIP_DIRS = {"previews": "vista previa de foto", "ultralytics": "configuración de Ultralytics",
             "timelapses": "videos generados por el visor anterior"}
PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic", ".heif",
                  ".mp4", ".mov", ".avi", ".mkv"}
WEIGHT_SUFFIXES = {".pt", ".pth", ".onnx", ".safetensors", ".engine", ".tflite", ".ckpt"}
TEMP_SUFFIXES = {".tmp", ".part"}
GB = 1024 ** 3


class BackupError(ValueError):
    pass


def human(size):
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


def _reason(rel):
    parts = PurePosixPath(rel).parts
    if parts[0] in SKIP_DIRS:
        return SKIP_DIRS[parts[0]]
    if parts[0].startswith((STAGING_PREFIX, ASIDE_PREFIX)):
        return "copia de una restauración anterior"
    suffix = PurePosixPath(rel).suffix.lower()
    if suffix in PHOTO_SUFFIXES:
        return "foto o video"
    if suffix in WEIGHT_SUFFIXES:
        return "pesos de modelo"
    if suffix in TEMP_SUFFIXES:
        return "archivo temporal"
    return None


def plan(data_dir, skip=()):
    """Qué entra en el respaldo y qué queda fuera, sin leer el contenido."""
    data_dir = Path(data_dir).resolve()
    if not data_dir.is_dir():
        raise BackupError(f"No existe la carpeta de datos {data_dir}.")
    skip = [p.resolve() for p in skip]
    files, excluded = [], {}
    for folder, dirs, names in os.walk(data_dir, followlinks=False):
        dirs.sort()
        for name in sorted(names):
            path = Path(folder) / name
            rel = path.relative_to(data_dir).as_posix()
            if any(path == s for s in skip):
                continue
            reason = "enlace simbólico" if path.is_symlink() else None if path.is_file() else "no es un archivo"
            reason = reason or _reason(rel)
            if reason:
                count, size = excluded.get(reason, (0, 0))
                excluded[reason] = (count + 1, size + (0 if path.is_symlink() else path.stat().st_size))
                continue
            files.append({"path": rel, "size": path.stat().st_size})
    return {"data_dir": str(data_dir), "files": files, "total_bytes": sum(f["size"] for f in files),
            "excluded": {k: {"files": c, "bytes": s} for k, (c, s) in sorted(excluded.items())}}


def _free(path):
    path = Path(path)
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free


def _target(output, now):
    output = Path(output)
    if output.suffixes[-2:] == [".tar", ".gz"]:
        return output
    return output / f"obra-respaldo-{now:%Y%m%d-%H%M%S}.tar.gz"


class _Hashing(io.RawIOBase):
    def __init__(self, stream):
        self.stream, self.sha = stream, hashlib.sha256()

    def readable(self):
        return True

    def readinto(self, buffer):
        data = self.stream.read(len(buffer))
        self.sha.update(data)
        buffer[:len(data)] = data
        return len(data)


def _sidecar(archive):
    return archive.with_name(archive.name + ".sha256")


def file_sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def create(data_dir, output, *, dry_run=False, yes=False, limit_gb=2.0, reserve_gb=1.0, log=print):
    """Escribe el respaldo. Antes informa el tamaño y se niega si el disco quedaría corto."""
    now = datetime.now(timezone.utc)
    archive = _target(output, now).resolve()
    data = Path(data_dir).resolve()
    if archive.is_relative_to(data):
        raise BackupError("El respaldo no puede guardarse dentro de la misma carpeta de datos; usa otra carpeta.")
    p = plan(data, skip=[archive, _sidecar(archive)])
    free = _free(archive.parent)
    log(f"Respaldo de {p['data_dir']}: {len(p['files'])} archivos, {human(p['total_bytes'])} sin comprimir.")
    for reason, value in p["excluded"].items():
        log(f"  Queda fuera ({reason}): {value['files']} archivos, {human(value['bytes'])}.")
    log(f"Destino: {archive} (libre en ese disco: {human(free)}). Comprimido suele ocupar bastante menos.")
    summary = {"archive": str(archive), "files": len(p["files"]), "total_bytes": p["total_bytes"],
               "excluded": p["excluded"], "free_bytes": free, "written": False}
    if not p["files"]:
        raise BackupError("No hay nada que respaldar en esa carpeta.")
    if free - p["total_bytes"] < reserve_gb * GB:
        raise BackupError(f"Poco espacio: quedarían menos de {reserve_gb:g} GB libres. Libera espacio o elige "
                          "otra carpeta con --output.")
    if p["total_bytes"] > limit_gb * GB and not yes:
        raise BackupError(f"El respaldo pasa de {limit_gb:g} GB. Revisa la lista de arriba y repite con --yes "
                          "si de verdad quieres escribirlo.")
    if dry_run:
        log("Prueba sin escribir (--dry-run): no se creó ningún archivo.")
        return summary
    if archive.exists():
        raise BackupError(f"Ya existe {archive}; no se sobrescribe.")
    archive.parent.mkdir(parents=True, exist_ok=True)
    part = archive.with_name(archive.name + ".part")
    entries = []
    try:
        with tarfile.open(part, "w:gz", compresslevel=6, format=tarfile.PAX_FORMAT) as tar:
            for item in p["files"]:
                path = data / item["path"]
                try:
                    stream = path.open("rb")
                except FileNotFoundError:
                    log(f"  Desapareció mientras se respaldaba y se omite: {item['path']}")
                    continue
                with stream:
                    stat = os.fstat(stream.fileno())
                    info = tarfile.TarInfo(f"{PREFIX}/{item['path']}")
                    info.size, info.mtime, info.mode = stat.st_size, int(stat.st_mtime), 0o644
                    reader = _Hashing(stream)
                    tar.addfile(info, io.BufferedReader(reader, 1024 * 1024))
                    entries.append({"path": item["path"], "size": stat.st_size, "sha256": reader.sha.hexdigest()})
            manifest = {"format": FORMAT, "version": VERSION, "created_at": now.isoformat(),
                        "source": p["data_dir"], "files": entries, "total_bytes": sum(e["size"] for e in entries),
                        "excluded": p["excluded"],
                        "note": "Sin fotos ni pesos. Restaurar con: obra restore ARCHIVO"}
            raw = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
            info = tarfile.TarInfo(MANIFEST)
            info.size, info.mtime, info.mode = len(raw), int(now.timestamp()), 0o644
            tar.addfile(info, io.BytesIO(raw))
        os.replace(part, archive)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    sha = file_sha256(archive)
    _sidecar(archive).write_text(f"{sha}  {archive.name}\n", encoding="utf-8")
    size = archive.stat().st_size
    log(f"Listo: {archive} ({human(size)}), SHA-256 {sha}.")
    return {**summary, "files": len(entries), "total_bytes": manifest["total_bytes"], "written": True,
            "archive_bytes": size, "archive_sha256": sha}


def _safe_name(name):
    path = PurePosixPath(name)
    if name == MANIFEST:
        return None
    if path.is_absolute() or ".." in path.parts or "\\" in name or len(path.parts) < 2 or path.parts[0] != PREFIX:
        raise BackupError(f"El respaldo trae una ruta no permitida: {name!r}.")
    rel = PurePosixPath(*path.parts[1:]).as_posix()
    if _reason(rel) in ("copia de una restauración anterior",):
        raise BackupError(f"El respaldo trae una ruta no permitida: {name!r}.")
    return rel


def _read(archive, staging=None):
    """Recorre el archivo una vez; si hay staging, escribe ahí cada archivo. Devuelve manifiesto y hashes."""
    seen, manifest = {}, None
    try:
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar:
                if member.isdir():
                    continue
                if not member.isfile():
                    raise BackupError(f"El respaldo trae algo que no es un archivo normal: {member.name!r}.")
                rel = _safe_name(member.name)
                source = tar.extractfile(member)
                if rel is None:
                    if manifest is not None:
                        raise BackupError("El respaldo trae dos manifiestos.")
                    manifest = json.loads(source.read(64 * 1024 * 1024).decode("utf-8"))
                    continue
                if rel in seen:
                    raise BackupError(f"El respaldo repite el archivo {rel}.")
                h, size, sink = hashlib.sha256(), 0, None
                if staging is not None:
                    dest = staging / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    sink = dest.open("wb")
                try:
                    for chunk in iter(lambda: source.read(1024 * 1024), b""):
                        h.update(chunk)
                        size += len(chunk)
                        if sink:
                            sink.write(chunk)
                finally:
                    if sink:
                        sink.close()
                        os.utime(dest, (member.mtime, member.mtime))
                seen[rel] = {"size": size, "sha256": h.hexdigest()}
    except (tarfile.TarError, EOFError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        if isinstance(exc, OSError) and exc.errno:
            raise  # disco lleno, permisos: no es culpa del respaldo
        raise BackupError(f"El archivo está dañado o no es un respaldo de Obra: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise BackupError("No es un respaldo de Obra en el Tiempo (falta manifest.json).")
    if manifest.get("version") != VERSION:
        raise BackupError(f"Versión de respaldo {manifest.get('version')} no soportada; esta versión lee la {VERSION}.")
    expected = {f["path"]: f for f in manifest.get("files", [])}
    problems = [f"falta {p}" for p in expected if p not in seen]
    problems += [f"sobra {p}" for p in seen if p not in expected]
    problems += [f"{p} no coincide con su SHA-256" for p in expected
                 if p in seen and (seen[p]["sha256"] != expected[p]["sha256"] or seen[p]["size"] != expected[p]["size"])]
    if problems:
        raise BackupError("El respaldo no pasó la verificación: " + "; ".join(problems[:5])
                          + (f" (y {len(problems) - 5} más)" if len(problems) > 5 else "") + ".")
    return manifest


def restore(archive, data_dir, *, dry_run=False, replace=False, reserve_gb=0.2, log=print):
    archive, data = Path(archive).resolve(), Path(data_dir).resolve()
    if not archive.is_file():
        raise BackupError(f"No existe el respaldo {archive}.")
    sidecar = _sidecar(archive)
    if sidecar.is_file():
        expected = sidecar.read_text(encoding="utf-8").split()[0].lower()
        if file_sha256(archive) != expected:
            raise BackupError(f"El SHA-256 del archivo no coincide con {sidecar.name}: el respaldo está dañado.")
        log(f"SHA-256 del archivo correcto ({sidecar.name}).")
    if dry_run:
        manifest = _read(archive)
        conflicts = _conflicts(manifest, data)
        log(f"Respaldo verificado: {len(manifest['files'])} archivos, {human(manifest['total_bytes'])}, "
            f"creado {manifest['created_at']}. No se escribió nada (--dry-run).")
        if conflicts:
            log(f"Reemplazaría {len(conflicts)} archivos distintos que ya hay en {data}.")
        return {"verified": True, "files": len(manifest["files"]), "total_bytes": manifest["total_bytes"],
                "created_at": manifest["created_at"], "would_replace": len(conflicts), "restored": False}
    data.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar:
        names = [m for m in tar.getmembers() if m.isfile()]
    needed = sum(m.size for m in names)
    free = _free(data)
    log(f"Se van a escribir {human(needed)} en {data} (libre: {human(free)}).")
    if free - needed < reserve_gb * GB:
        raise BackupError("No hay espacio suficiente en el destino para restaurar. Libera espacio primero.")
    staging = data / f"{STAGING_PREFIX}{datetime.now(timezone.utc):%Y%m%d-%H%M%S-%f}"
    staging.mkdir()
    try:
        manifest = _read(archive, staging)
        conflicts = _conflicts(manifest, data)
        if conflicts and not replace:
            raise BackupError(f"En {data} ya hay {len(conflicts)} archivos distintos a los del respaldo (por ejemplo "
                              f"{conflicts[0]}). No se tocó nada. Repite con --replace para reemplazarlos; los "
                              f"actuales se guardan en una carpeta {ASIDE_PREFIX}… dentro de los datos.")
        aside = None
        if conflicts:
            aside = data / f"{ASIDE_PREFIX}{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
            for rel in conflicts:
                (aside / rel).parent.mkdir(parents=True, exist_ok=True)
                os.replace(data / rel, aside / rel)
        for item in manifest["files"]:
            dest = data / item["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staging / item["path"], dest)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    log(f"Restaurados {len(manifest['files'])} archivos en {data}."
        + (f" Los {len(conflicts)} reemplazados quedaron en {aside}; bórralos cuando todo esté bien." if aside else ""))
    return {"verified": True, "restored": True, "files": len(manifest["files"]), "total_bytes": manifest["total_bytes"],
            "created_at": manifest["created_at"], "replaced": len(conflicts), "previous_copy": str(aside) if aside else None}


def _conflicts(manifest, data):
    out = []
    for item in manifest["files"]:
        path = data / item["path"]
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise BackupError(f"En el destino, {item['path']} no es un archivo normal; revísalo a mano.")
        if path.is_file() and (path.stat().st_size != item["size"] or file_sha256(path) != item["sha256"]):
            out.append(item["path"])
    return out
