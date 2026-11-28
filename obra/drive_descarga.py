"""Bajar una carpeta pública de Google Drive para analizarla como una carpeta local.

Es la opción «pegar un link» del asistente «Nueva obra». Solo habla con Google
(``drive.google.com`` y, con clave, ``www.googleapis.com``); el link se reduce a su
identificador de carpeta, así que no se puede usar para pedir otras direcciones.

Dos formas de listar la carpeta:

- Con ``OBRA_GOOGLE_API_KEY`` (clave gratuita de Google Cloud, solo para leer archivos
  públicos): Drive API v3. Trae tamaños exactos y no tiene tope de fotos.
- Sin clave: la vista pública incrustada de la carpeta (``embeddedfolderview``). No trae
  tamaños y Google puede mostrar menos archivos de los que hay; la página avisa y pide
  comparar el número con el de Drive.

Antes de cada foto se revisa el espacio libre y se detiene si quedaría menos de la reserva.
Las fotos ya bajadas no se vuelven a bajar, así que un corte se retoma donde quedó.
"""
import html
import json
import os
import re
import shutil
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

from .drive import folder_id_from_url, valid_id
from .inventory import EXTENSIONS

MAX_FILES = 20000
MAX_DEPTH = 6
MAX_PHOTO_BYTES = 50 * 1024 * 1024
GUESS_PHOTO_BYTES = 1_500_000
FOLDER_MIME = "application/vnd.google-apps.folder"
USER_AGENT = "ObraEnElTiempo/0.1"


class DriveDownloadError(ValueError):
    pass


def _get(url, timeout=30, limit=None):
    """GET sencillo. Devuelve (tipo de contenido, bytes). Se reemplaza en las pruebas."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            length = int(response.headers.get("Content-Length") or 0)
            if limit and length > limit:
                raise DriveDownloadError("Un archivo de Drive pasa del tamaño máximo permitido para una foto.")
            data = response.read((limit + 1) if limit else -1)
            if limit and len(data) > limit:
                raise DriveDownloadError("Un archivo de Drive pasa del tamaño máximo permitido para una foto.")
            return response.headers.get_content_type(), data
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 404):
            raise DriveDownloadError("Drive no deja leer esa carpeta. Revisa que esté compartida como "
                                     "«Cualquier persona con el enlace».") from exc
        raise DriveDownloadError("Drive no respondió bien. Intenta de nuevo más tarde.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise DriveDownloadError("No hay conexión con Google Drive desde el servidor.") from exc


def _safe_name(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", html.unescape(name)).strip().strip(".")
    return name[:180] or "sin-nombre"


def _is_photo(name, mime=None):
    return PurePosixPath(name).suffix.lower() in EXTENSIONS and (mime is None or mime.startswith("image/"))


def _list_api(folder_id, key, get):
    """Drive API v3 con clave: hijos de una carpeta, con paginación."""
    items, token = [], None
    while True:
        query = {"q": f"'{folder_id}' in parents and trashed = false", "key": key, "pageSize": 1000,
                 "fields": "nextPageToken,files(id,name,mimeType,size)",
                 "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"}
        if token:
            query["pageToken"] = token
        _, data = get("https://www.googleapis.com/drive/v3/files?" + urllib.parse.urlencode(query))
        try:
            payload = json.loads(data)
        except ValueError as exc:
            raise DriveDownloadError("Drive devolvió una respuesta que no se entiende.") from exc
        for f in payload.get("files", []):
            items.append({"id": f["id"], "name": f["name"], "folder": f.get("mimeType") == FOLDER_MIME,
                          "mime": f.get("mimeType"), "size": int(f["size"]) if f.get("size") else None})
        token = payload.get("nextPageToken")
        if not token:
            return items


ENTRY = re.compile(r'<div class="flip-entry" id="entry-([A-Za-z0-9_-]{10,200})".*?<a href="([^"]+)".*?'
                   r'<div class="flip-entry-title">([^<]*)</div>', re.S)


def parse_embedded(page):
    """Archivos y subcarpetas de la vista pública incrustada de una carpeta."""
    items = []
    for match in ENTRY.finditer(page):
        file_id, href, title = match.groups()
        items.append({"id": file_id, "name": html.unescape(title), "folder": "/folders/" in href,
                      "mime": None, "size": None})
    return items


def _list_page(folder_id, get):
    url = "https://drive.google.com/embeddedfolderview?" + urllib.parse.urlencode({"id": folder_id})
    mime, data = get(url)
    page = data.decode("utf-8", "replace")
    if "flip-entry" not in page and "flip-list" not in page and "flip-entries" not in page:
        raise DriveDownloadError("Drive no mostró el contenido de la carpeta. Revisa que esté compartida como "
                                 "«Cualquier persona con el enlace».")
    return parse_embedded(page)


def list_folder(url, api_key=None, get=None, max_files=MAX_FILES):
    """Lista las fotos de una carpeta pública y sus subcarpetas (cada subcarpeta, una cámara)."""
    get = get or _get
    root_id = folder_id_from_url(url.strip())
    method = "api" if api_key else "pagina"
    photos, skipped, folders, seen = [], 0, 0, set()
    pending = [(root_id, "", 0)]
    while pending:
        folder_id, prefix, depth = pending.pop(0)
        if folder_id in seen:
            continue
        seen.add(folder_id)
        children = _list_api(folder_id, api_key, get) if api_key else _list_page(folder_id, get)
        names = set()
        for item in children:
            valid_id(item["id"])
            name = _safe_name(item["name"])
            if item["folder"]:
                folders += 1
                if depth < MAX_DEPTH:
                    pending.append((item["id"], f"{prefix}{name}/", depth + 1))
                continue
            if not _is_photo(name, item["mime"]):
                skipped += 1
                continue
            base, n = name, 2
            while name.lower() in names:
                stem = PurePosixPath(base)
                name, n = f"{stem.stem}-{n}{stem.suffix}", n + 1
            names.add(name.lower())
            photos.append({"id": item["id"], "path": prefix + name, "size": item["size"]})
            if len(photos) > max_files:
                raise DriveDownloadError(f"La carpeta tiene más de {max_files} fotos. Divídela en partes "
                                         "o usa Google Drive para escritorio y elige la carpeta.")
    known = all(p["size"] is not None for p in photos)
    total = sum(p["size"] or GUESS_PHOTO_BYTES for p in photos)
    return {"folder_id": root_id, "method": method, "photos": photos, "subfolders": folders,
            "other_files": skipped, "bytes": total, "bytes_exact": known}


def space_check(dest, needed, reserve):
    """¿Cabe? Mira el disco donde quedarán las fotos."""
    Path(dest).mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(dest).free
    return {"free_bytes": free, "needed_bytes": needed, "reserve_bytes": reserve, "ok": free - needed >= reserve}


def download(listing, dest, reserve, progress=None, cancelled=None, get=None):
    """Baja las fotos de ``listing`` a ``dest``. Retoma: salta las que ya están completas."""
    get = get or _get
    dest = Path(dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    photos = listing["photos"]
    done = skipped = failed = 0
    errors = []
    for n, photo in enumerate(photos, 1):
        if cancelled and cancelled():
            break
        target = (dest / photo["path"]).resolve()
        if not target.is_relative_to(dest):
            raise DriveDownloadError("Nombre de archivo no válido en la carpeta de Drive.")
        if target.is_file() and (photo["size"] is None or target.stat().st_size == photo["size"]):
            skipped += 1
        else:
            need = photo["size"] or GUESS_PHOTO_BYTES
            if shutil.disk_usage(dest).free - need < reserve:
                raise DriveDownloadError(
                    f"Se detuvo la descarga para cuidar el disco: quedaría menos de "
                    f"{reserve / 1024 ** 3:.1f} GB libres. Van {done + skipped} de {len(photos)} fotos.".replace(".", ",", 1))
            url = "https://drive.google.com/uc?" + urllib.parse.urlencode({"export": "download", "id": photo["id"]})
            try:
                mime, data = get(url, limit=MAX_PHOTO_BYTES)
                if not mime.startswith("image/"):
                    raise DriveDownloadError("Drive no entregó una imagen (puede pedir permiso o confirmación).")
                target.parent.mkdir(parents=True, exist_ok=True)
                part = target.with_name(target.name + ".part")
                part.write_bytes(data)
                os.replace(part, target)
                done += 1
            except DriveDownloadError as exc:
                failed += 1
                errors.append({"path": photo["path"], "error": str(exc)})
                if failed >= 20 and done == 0:
                    raise DriveDownloadError(f"No se pudo bajar ninguna foto: {exc}") from exc
        if progress:
            progress(n, len(photos))
    return {"downloaded": done, "already_there": skipped, "failed": failed, "errors": errors[:50]}
