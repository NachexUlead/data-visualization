"""Video timelapse por obra y vista: un MP4 corto con las fotos útiles, para compartir.

No corre el detector. Toma las fotos del inventario de una vista de cámara y un rango de
fechas, deja fuera las que no sirven y las pasa a video, una tras otra:

- **Fotos útiles:** fuera las de un periodo de cámara no usable, las de noche y las que
  ``obra quality`` marcó (oscuras, sobreexpuestas, borrosas, encuadre distinto). Si la
  configuración no trae ``daylight``, se usa 06:00–18:00 para no llenar el video de fotos
  negras; ``include_night`` lo desactiva.
- **Una vista a la vez:** las vistas de ``detection_filters`` o, sin ellas, la carpeta de
  cada cámara. Mezclar cámaras haría saltar el encuadre.
- **Opcional:** las cajas de draga y vagoneta de la corrida activa (sin las que descarta el
  filtro, como en la línea de tiempo) y el estado trabajando/parada de ``obra work-state``.

El video se genera **por partes** (``part_frames`` fotos por archivo). Cada foto se abre,
se dibuja y se entrega al codificador sin guardar imágenes intermedias. Antes de cada parte
se mira el espacio libre: si después de la parte quedarían menos de ``min_free_mb``, se
detiene con las partes ya hechas. Una exportación interrumpida retoma donde quedó. Las
partes se pueden unir en un solo MP4 sin recodificar (``join``), y se borran al unirlas.
"""
import re
import shutil
import threading
import unicodedata
from datetime import date, datetime, time
from pathlib import Path

from .activity import MACHINE_CLASSES
from .analysis import fingerprint
from .storage import now, read_json, source_key, write_json

FOLDER = "timelapses"
DEFAULTS = {"fps": 8, "width": 1280, "part_frames": 480, "min_free_mb": 500, "every_minutes": 0,
            "max_frames": None, "crf": 26}
WEB_MAX_FRAMES = 5000
DEFAULT_DAYLIGHT = ("06:00", "18:00")
NO_VIEW = "sin-vista"
BYTES_PER_PIXEL_GUESS = .06  # estimación inicial por cuadro con crf 26 (algo alta a propósito); luego se usa lo real
SKIP_LABELS = {"sin_fecha": "Sin fecha y hora de captura", "periodo_no_usable": "Periodo de cámara no usable",
               "noche": "De noche o fuera del horario diurno", "oscura": "Oscura", "sobreexpuesta": "Sobreexpuesta",
               "sin_contraste": "Sin contraste", "borrosa": "Borrosa o desenfocada",
               "encuadre": "Encuadre distinto al de la cámara", "sin_maquinaria": "Sin maquinaria (filtro pedido)",
               "espaciado": "Saltada por el espaciado mínimo", "recorte": "Saltada para no pasar del máximo de cuadros"}
CLASS_COLORS = {"draga": (255, 176, 0), "vagoneta": (0, 188, 255)}
STATE_TEXT = {"trabajando": "trabajando", "parada": "parada", "sin_dato": "sin dato"}
STATE_COLORS = {"trabajando": (46, 184, 92), "parada": (226, 75, 74), "sin_dato": (150, 150, 150)}
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,150}$")


class Cancelled(Exception):
    pass


def _day(value, name):
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} debe ser una fecha AAAA-MM-DD.") from exc


def _moment(entry):
    try:
        return datetime.fromisoformat(entry["captured_at"]).replace(tzinfo=None) if entry.get("captured_at") else None
    except ValueError:
        return None


def _safe(text):
    """Nombre de archivo ASCII: «Obra sintética» → «Obra-sintetica»."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"-+", "-", "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in plain)).strip("-") or "obra"


def options(raw=None):
    """Valida las opciones de exportación y completa los valores por omisión."""
    o = {**DEFAULTS, "date_from": None, "date_to": None, "view": None, "boxes": False, "work_state": False,
         "classes": None, "include_filtered": False, "include_night": False, "only_machines": False,
         "rotation": None, **{k: v for k, v in (raw or {}).items() if v is not None}}
    o["date_from"], o["date_to"] = _day(o["date_from"], "date_from"), _day(o["date_to"], "date_to")
    if o["date_from"] and o["date_to"] and o["date_from"] > o["date_to"]:
        raise ValueError("date_from no puede ser posterior a date_to.")
    checks = {"fps": (1, 60), "width": (160, 3840), "part_frames": (2, 100000), "min_free_mb": (0, 10 ** 6),
              "every_minutes": (0, 7 * 24 * 60), "crf": (12, 40)}
    for key, (low, high) in checks.items():
        value = o[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"{key} debe ser un número entre {low} y {high}.")
    for key in ("fps", "width", "part_frames", "crf"):
        o[key] = int(o[key])
    if o["max_frames"] is not None and (isinstance(o["max_frames"], bool) or not isinstance(o["max_frames"], int)
                                        or o["max_frames"] < 2):
        raise ValueError("max_frames debe ser un entero mayor o igual a 2.")
    if o["rotation"] not in (None, 0, 180):
        raise ValueError("rotation debe ser 0 o 180.")
    if o["classes"] is not None:
        o["classes"] = [name for name in MACHINE_CLASSES if name in o["classes"]] or None
    if o["work_state"]:
        o["boxes"] = True  # el estado se lee sobre la caja de cada draga
    return o


def _flags(c, entry, report, night_window):
    from .periods import period_flags
    flags, _ = period_flags(c, entry)
    if night_window and "noche" not in flags:
        moment = _moment(entry)
        if moment and not night_window[0] <= moment.time() < night_window[1]:
            flags.append("noche")
    quality = report.get(entry["id"])
    if quality and quality.get("source_key") == source_key(entry):
        flags += [f for f in quality.get("flags", []) if f not in flags]
    return flags


def _view_keys(c, entries):
    """(modo, {id_foto: clave}, etiquetas). Vistas de detection_filters o carpeta de cámara."""
    from .detection_filters import parse_config, view_for
    filters = parse_config(c.get("detection_filters"))
    if filters and filters["views"]:
        labels = {v["id"]: v.get("description") or v["id"] for v in filters["views"]}
        labels[NO_VIEW] = "Fotos sin vista asignada"
        keys = {}
        for e in entries:
            view = view_for(e, filters["views"])
            keys[e["id"]] = view["id"] if view else NO_VIEW
        return "vistas", keys, labels, {v["id"]: v.get("zone") for v in filters["views"]}
    keys = {e["id"]: e.get("folder_hint") or "" for e in entries}
    labels = {k: (f"Carpeta «{k}»" if k else "Carpeta principal") for k in set(keys.values())}
    return "carpetas", keys, labels, {}


def select(c, raw=None):
    """Elige las fotos del video sin abrir ninguna. Devuelve el plan completo."""
    from .api import timeline_for
    from .daily_report import obra_name

    o = options(raw)
    timeline = timeline_for(c)
    inv = timeline["inventory"]
    entries = inv.get("entries", [])
    detection = timeline["detection"]
    results = (detection or {}).get("images", {})
    parameters = (detection or {}).get("parameters", {})
    model_classes = parameters.get("classes") or ([parameters["class"]] if parameters.get("class") else [])
    available = [name for name in MACHINE_CLASSES if name in model_classes]
    wanted = [n for n in available if not o["classes"] or n in o["classes"]]
    threshold = parameters.get("confidence")
    filters_configured = bool(((detection or {}).get("filters") or {}).get("configured"))

    window = None
    if not o["include_night"] and not c.get("daylight"):
        window = tuple(time.fromisoformat(v) for v in DEFAULT_DAYLIGHT)
    report = read_json(c["out"] / "quality.json", {}).get("images", {})
    mode, keys, labels, zones = _view_keys(c, entries)

    def kept(box):
        if box["class"] not in wanted or (threshold is not None and box["score"] < threshold):
            return False
        return o["include_filtered"] or box.get("filter", {}).get("status", "kept") == "kept"

    groups = {}
    for e in entries:
        day = e.get("captured_date")
        if (o["date_from"] or o["date_to"]) and not day:
            continue
        if (o["date_from"] and day < o["date_from"]) or (o["date_to"] and day > o["date_to"]):
            continue
        groups.setdefault(keys[e["id"]], {"all": 0, "useful": []})["all"] += 1
        group = groups[keys[e["id"]]]
        reasons = ["sin_fecha"] if _moment(e) is None else _flags(c, e, report, window)
        if o["include_night"]:
            reasons = [r for r in reasons if r != "noche"]
        group.setdefault("skipped", {})
        if reasons:
            for r in reasons:
                group["skipped"][r] = group["skipped"].get(r, 0) + 1
            continue
        group["useful"].append(e)

    views = [{"id": k, "label": labels.get(k, k), "photos": g["all"], "useful": len(g["useful"])}
             for k, g in sorted(groups.items(), key=lambda kv: (-len(kv[1]["useful"]), -kv[1]["all"], kv[0]))]
    view = o["view"]
    if view is None:
        view = views[0]["id"] if views else None
    elif view not in groups:
        raise ValueError(f"La vista «{view}» no tiene fotos en ese rango.")
    group = groups.get(view, {"all": 0, "useful": [], "skipped": {}})
    skipped = dict(group.get("skipped", {}))
    photos = sorted(group["useful"], key=lambda e: (_moment(e), e["id"]))

    frames = []
    for e in photos:
        result = results.get(e["id"])
        boxes = [b for b in (result or {}).get("boxes", []) if kept(b)] if result else []
        if o["only_machines"] and not boxes:
            skipped["sin_maquinaria"] = skipped.get("sin_maquinaria", 0) + 1
            continue
        frames.append({"entry": e, "boxes": boxes, "processed": result is not None})
    if o["every_minutes"]:
        spaced, last = [], None
        for f in frames:
            moment = _moment(f["entry"])
            if last is None or (moment - last).total_seconds() >= o["every_minutes"] * 60:
                spaced.append(f)
                last = moment
        skipped["espaciado"] = len(frames) - len(spaced)
        frames = spaced
    if o["max_frames"] and len(frames) > o["max_frames"]:
        step = (len(frames) - 1) / (o["max_frames"] - 1)
        picked = [frames[round(i * step)] for i in range(o["max_frames"])]
        skipped["recorte"] = len(frames) - len(picked)
        frames = picked
    skipped = {k: v for k, v in skipped.items() if v}

    work, work_note = None, None
    if o["work_state"]:
        if not detection or not detection.get("signature"):
            work_note = "Sin detección: no se puede mostrar si la draga trabaja."
        else:
            from .work_state import load
            work, work_note = load(c, detection["signature"], detection["sample_id"])
    rotations = _rotations(c, [f["entry"] for f in frames], results, parameters, o["rotation"])
    for f in frames:
        f["rotation"] = rotations[f["entry"]["id"]]
        if work:
            states = (work.get("images", {}).get(f["entry"]["id"]) or {}).get("boxes", {})
            f["states"] = {box_id: v.get("state") for box_id, v in states.items()}

    first = frames[0]["entry"] if frames else None
    width, height = _frame_size(c, first, o["width"])
    estimate = int(width * height * BYTES_PER_PIXEL_GUESS * len(frames)) if frames else 0
    parts = (len(frames) + o["part_frames"] - 1) // o["part_frames"] if frames else 0
    signature = fingerprint({"v": 1, "o": {k: o[k] for k in sorted(o) if k not in ("min_free_mb",)},
                             "frames": [[f["entry"]["id"], source_key(f["entry"]), f["rotation"],
                                         [[b["id"], b["class"], b["box"]] for b in f["boxes"]] if o["boxes"] else [],
                                         sorted((f.get("states") or {}).items())] for f in frames],
                             "size": [width, height]})
    obra = obra_name(c, inv)
    stem = _safe(f"timelapse-{obra}-{view or 'obra'}-{o['date_from'] or 'inicio'}_{o['date_to'] or 'fin'}")[:110] \
        + f"-{signature[:8]}"
    folder = c["out"] / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    return {
        "obra": obra, "mode": mode, "view": view, "view_label": labels.get(view, view) if view is not None else None,
        "views": views, "zone": zones.get(view),
        "options": {k: o[k] for k in ("date_from", "date_to", "fps", "width", "part_frames", "every_minutes",
                                      "max_frames", "boxes", "work_state", "classes", "include_filtered",
                                      "include_night", "only_machines", "rotation", "min_free_mb")},
        "detection_available": detection is not None, "available_classes": available, "classes": wanted,
        "filters_configured": filters_configured,
        "work_state": {"requested": o["work_state"], "available": work is not None, "note": work_note},
        "summary": {
            "photos_in_range": group["all"], "frames": len(frames),
            "with_machines": sum(bool(f["boxes"]) for f in frames),
            "processed": sum(f["processed"] for f in frames),
            "first": first.get("captured_at") if first else None,
            "last": frames[-1]["entry"].get("captured_at") if frames else None,
            "seconds": round(len(frames) / o["fps"], 1), "parts": parts,
            "width": width, "height": height, "estimated_bytes": estimate,
            "free_bytes": shutil.disk_usage(folder).free,
            "skipped": skipped, "skipped_labels": {k: SKIP_LABELS.get(k, k) for k in skipped},
        },
        "signature": signature, "stem": stem,
        "_frames": frames, "_options": o,
    }


def _rotations(c, entries, results, parameters, override):
    from .analysis import camera_rotations
    if override is not None:
        return {e["id"]: override for e in entries}
    values = camera_rotations(c, entries)
    run_default = parameters.get("rotation") if parameters.get("rotation") in (0, 180) else None
    for e in entries:
        result = results.get(e["id"]) or {}
        if result.get("rotation") in (0, 180):
            values[e["id"]] = result["rotation"]
        elif run_default == 180 and values[e["id"]] == 0:
            values[e["id"]] = 180
    return values


def _frame_size(c, entry, wanted):
    """Ancho pedido (sin agrandar fotos chicas) y alto según la primera foto; pares para H.264."""
    w, h = (entry or {}).get("width"), (entry or {}).get("height")
    if entry and (not w or not h):
        from PIL import Image

        from .sources import open_source
        try:
            # Solo lee la cabecera; el giro EXIF de 90° cambia ancho por alto.
            with open_source(c, entry) as (source, _sha), Image.open(source) as raw:
                w, h = raw.size
                if raw.getexif().get(0x0112) in (5, 6, 7, 8):
                    w, h = h, w
        except OSError:
            w, h = None, None
    if not w or not h:
        w, h = 1600, 1200
    width = min(wanted, w)
    height = round(width * h / w)
    return width - width % 2, max(2, height - height % 2)


def public(plan):
    return {k: v for k, v in plan.items() if not k.startswith("_")}


# --- Dibujo de cada cuadro -------------------------------------------------------------


def _font(size, bold=False):
    from .heatmap import _font as heat_font
    return heat_font(size, bold)


def _stamp(value):
    if not value:
        return "Sin fecha"
    d = value[:10].split("-")
    return f"{d[2]}/{d[1]}/{d[0]} {value[11:16]}"


def render_frame(c, frame, plan, size):
    """Abre la foto, la gira, dibuja las cajas pedidas y la franja con obra, vista y hora."""
    from PIL import Image, ImageDraw, ImageOps

    from .sources import open_source

    o = plan["_options"]
    width, height = size
    with open_source(c, frame["entry"]) as (source, _sha), Image.open(source) as raw:
        photo = ImageOps.exif_transpose(raw).convert("RGB")
    rotated = frame["rotation"] == 180
    if rotated:
        photo = photo.rotate(180)
    # Encaja la foto en el cuadro fijo del video (todas las partes miden lo mismo).
    scale = min(width / photo.width, height / photo.height)
    pw, ph = max(1, round(photo.width * scale)), max(1, round(photo.height * scale))
    canvas = Image.new("RGB", (width, height), (0, 0, 0))
    ox, oy = (width - pw) // 2, (height - ph) // 2
    canvas.paste(photo.resize((pw, ph), Image.Resampling.LANCZOS), (ox, oy))
    draw = ImageDraw.Draw(canvas, "RGBA")
    unit = max(1.0, width / 1280)
    label_font = _font(round(17 * unit), True)
    states = frame.get("states") or {}
    photo_states = []
    if o["boxes"]:
        for box in frame["boxes"]:
            x1, y1, x2, y2 = box["box"]
            if rotated:
                x1, y1, x2, y2 = 1 - x2, 1 - y2, 1 - x1, 1 - y1
            rect = [ox + x1 * pw, oy + y1 * ph, ox + x2 * pw, oy + y2 * ph]
            color = CLASS_COLORS.get(box["class"], (255, 255, 255))
            text = box["class"].capitalize()
            state = states.get(box["id"]) if o["work_state"] and box["class"] == "draga" else None
            if state:
                photo_states.append(state)
                text += f" · {STATE_TEXT.get(state, state)}"
            draw.rectangle(rect, outline=(0, 0, 0, 160), width=max(2, round(5 * unit)))
            draw.rectangle(rect, outline=color, width=max(1, round(3 * unit)))
            tw = draw.textlength(text, font=label_font)
            th = round(24 * unit)
            ty = rect[1] - th if rect[1] - th >= 0 else rect[1]
            tag_color = STATE_COLORS[state] if state in STATE_COLORS else color
            draw.rectangle([rect[0], ty, rect[0] + tw + 12 * unit, ty + th], fill=(*tag_color, 235))
            ink = (255, 255, 255) if state in ("trabajando", "parada") else (20, 20, 20)
            draw.text((rect[0] + 6 * unit, ty + th / 2), text, font=label_font, fill=ink, anchor="lm")
    if o["work_state"] and plan["work_state"]["available"] and frame["processed"] and not photo_states \
            and any(b["class"] == "draga" for b in frame["boxes"]):
        photo_states.append("sin_dato")

    # Franja inferior semitransparente: se lee sobre cualquier foto.
    band = round(46 * unit)
    draw.rectangle([0, height - band, width, height], fill=(0, 0, 0, 170))
    text_font, bold_font = _font(round(19 * unit)), _font(round(21 * unit), True)
    pad = round(16 * unit)
    middle = height - band / 2
    stamp = _stamp(frame["entry"].get("captured_at"))
    draw.text((width - pad, middle), stamp, font=bold_font, fill=(255, 255, 255), anchor="rm")
    left = f"{plan['obra']} · {plan['view_label']}"
    room = width - 3 * pad - draw.textlength(stamp, font=bold_font)
    if o["work_state"]:
        from .work_state import photo_state
        chosen = photo_state(photo_states)
        chip = {"trabajando": "Draga trabajando", "parada": "Draga parada", "sin_dato": "Draga sin dato"}.get(chosen)
        if chip:
            cw = draw.textlength(chip, font=bold_font) + 2 * pad
            cx = width - pad * 2 - draw.textlength(stamp, font=bold_font) - cw
            draw.rounded_rectangle([cx, middle - band * .34, cx + cw, middle + band * .34], radius=round(8 * unit),
                                   fill=(*STATE_COLORS[chosen], 255))
            draw.text((cx + cw / 2, middle), chip, font=bold_font, fill=(255, 255, 255), anchor="mm")
            room = cx - 2 * pad
    while left and draw.textlength(left, font=text_font) > room:
        left = left[:-2].rstrip() + "…" if len(left) > 2 else ""
    draw.text((pad, middle), left, font=text_font, fill=(235, 235, 235), anchor="lm")
    return canvas


# --- Codificación por partes -----------------------------------------------------------


def _codec():
    import av
    for name in ("libx264", "mpeg4"):
        try:
            av.codec.Codec(name, "w")
            return name
        except Exception:  # noqa: BLE001 - PyAV lanza distintos errores según la versión
            continue
    raise ValueError("Esta instalación de PyAV no trae codificador H.264 ni MPEG-4.")


def _encode_part(c, plan, frames, path, size, cancel=None, tick=None):
    """Escribe una parte MP4 en un archivo temporal y lo renombra al terminar."""
    try:
        import av
    except ImportError as exc:
        raise ImportError("Falta PyAV para escribir video: pip install av") from exc
    o = plan["_options"]
    codec = _codec()
    tmp = path.with_name(path.name + ".part")
    container = av.open(str(tmp), mode="w", format="mp4", options={"movflags": "+faststart"})
    try:
        stream = container.add_stream(codec, rate=o["fps"])
        stream.width, stream.height = size
        stream.pix_fmt = "yuv420p"
        if codec == "libx264":
            # Sin cuadros B, cada parte empieza limpia y se puede unir sin recodificar.
            stream.options = {"crf": str(o["crf"]), "preset": "veryfast", "bf": "0", "tune": "stillimage"}
        else:
            stream.bit_rate = 4_000_000
        for frame in frames:
            if cancel and cancel.is_set():
                raise Cancelled()
            image = render_frame(c, frame, plan, size)
            for packet in stream.encode(av.VideoFrame.from_image(image)):
                container.mux(packet)
            if tick:
                tick()
        for packet in stream.encode(None):
            container.mux(packet)
    except BaseException:
        container.close()
        tmp.unlink(missing_ok=True)
        raise
    container.close()
    tmp.replace(path)
    return path.stat().st_size


def _manifest_path(folder):
    return folder / "manifest.json"


def export(c, raw=None, cancel=None, progress=None, join=False):
    """Genera (o retoma) las partes del video. Devuelve el manifiesto."""
    plan = select(c, raw)
    o, frames = plan["_options"], plan["_frames"]
    if len(frames) < 2:
        raise ValueError("Hacen falta al menos 2 fotos útiles en esa vista y rango para armar un video.")
    folder = c["out"] / FOLDER / plan["stem"]
    folder.mkdir(parents=True, exist_ok=True)
    manifest = read_json(_manifest_path(folder))
    if not manifest or manifest.get("signature") != plan["signature"]:
        manifest = {"signature": plan["signature"], "stem": plan["stem"], "created_at": now(),
                    "obra": plan["obra"], "view": plan["view"], "view_label": plan["view_label"],
                    "options": plan["options"], "summary": {k: v for k, v in plan["summary"].items() if k != "free_bytes"},
                    "parts": [], "status": "en_curso"}
    if manifest.get("status") == "completo" and manifest.get("joined") \
            and (folder / manifest["joined"]["file"]).is_file():
        return {**manifest, "folder": str(folder), "encoded_frames": 0}
    size = (plan["summary"]["width"], plan["summary"]["height"])
    chunks = [frames[i:i + o["part_frames"]] for i in range(0, len(frames), o["part_frames"])]
    done = {p["file"]: p for p in manifest["parts"] if (folder / p["file"]).is_file()
            and (folder / p["file"]).stat().st_size == p["bytes"]}
    reserve = int(o["min_free_mb"] * 1024 * 1024)
    total, encoded = len(frames), 0
    state = {"frame": 0}

    def tick():
        state["frame"] += 1
        if progress:
            progress(state["frame"], total)

    written, per_frame = [], None
    for index, chunk in enumerate(chunks):
        name = f"{plan['stem']}-parte-{index + 1:02d}.mp4"
        if name in done:
            state["frame"] += len(chunk)
            if progress:
                progress(state["frame"], total)
            written.append(done[name])
            continue
        guess = per_frame or size[0] * size[1] * BYTES_PER_PIXEL_GUESS
        need = int(guess * len(chunk))
        free = shutil.disk_usage(folder).free
        if free - need < reserve:
            manifest.update(status="sin_espacio", message=(
                f"Se detuvo antes de la parte {index + 1} de {len(chunks)}: quedan {free // 2 ** 20} MB libres y "
                f"la parte necesita unos {need // 2 ** 20} MB más los {o['min_free_mb']} MB de reserva. "
                "Libera espacio y vuelve a exportar: retoma desde esta parte."), updated_at=now())
            manifest["parts"] = written
            write_json(_manifest_path(folder), manifest)
            return {**manifest, "folder": str(folder)}
        try:
            bytes_written = _encode_part(c, plan, chunk, folder / name, size, cancel, tick)
        except Cancelled:
            manifest.update(status="cancelado", message="Exportación cancelada; las partes hechas se conservan.",
                            updated_at=now())
            manifest["parts"] = written
            write_json(_manifest_path(folder), manifest)
            return {**manifest, "folder": str(folder)}
        encoded += len(chunk)
        written.append({"file": name, "frames": len(chunk), "bytes": bytes_written,
                        "first": chunk[0]["entry"].get("captured_at"), "last": chunk[-1]["entry"].get("captured_at"),
                        "seconds": round(len(chunk) / o["fps"], 1)})
        per_frame = sum(p["bytes"] for p in written) / sum(p["frames"] for p in written)
        manifest["parts"] = written
        manifest["updated_at"] = now()
        write_json(_manifest_path(folder), manifest)
    manifest.update(status="completo", message=None, updated_at=now())
    manifest["parts"] = written
    manifest["total_bytes"] = sum(p["bytes"] for p in written)
    write_json(_manifest_path(folder), manifest)
    if join and len(manifest["parts"]) > 1:
        manifest = join_parts(c, plan["stem"])
    return {**manifest, "folder": str(folder), "encoded_frames": encoded}


def join_parts(c, stem, keep_parts=False):
    """Une las partes en un solo MP4 sin recodificar y, si sale bien, borra las partes."""
    import av

    folder = _export_folder(c, stem)
    manifest = read_json(_manifest_path(folder))
    if not manifest or manifest.get("status") != "completo":
        raise ValueError("Solo se unen exportaciones completas.")
    parts = manifest["parts"]
    if len(parts) < 2:
        return manifest
    need = sum(p["bytes"] for p in parts)
    if shutil.disk_usage(folder).free - need < int(manifest["options"].get("min_free_mb", 0) * 1024 * 1024):
        raise ValueError("No hay espacio para unir las partes; compártelas por separado o libera espacio.")
    target = folder / f"{stem}.mp4"
    tmp = target.with_name(target.name + ".part")
    out = av.open(str(tmp), mode="w", format="mp4", options={"movflags": "+faststart"})
    try:
        ostream, offset = None, 0
        for part in parts:
            with av.open(str(folder / part["file"])) as source:
                istream = source.streams.video[0]
                if ostream is None:
                    ostream = out.add_stream_from_template(istream)
                end = offset
                for packet in source.demux(istream):
                    if packet.dts is None:
                        continue
                    packet.pts += offset
                    packet.dts += offset
                    end = max(end, packet.pts + (packet.duration or 0))
                    packet.stream = ostream
                    out.mux(packet)
                offset = end
    except BaseException:
        out.close()
        tmp.unlink(missing_ok=True)
        raise
    out.close()
    tmp.replace(target)
    if not keep_parts:
        for part in parts:
            (folder / part["file"]).unlink(missing_ok=True)
    manifest["joined"] = {"file": target.name, "bytes": target.stat().st_size,
                          "frames": sum(p["frames"] for p in parts), "parts_kept": keep_parts}
    if not keep_parts:
        manifest["parts"] = []
    manifest["total_bytes"] = target.stat().st_size + (need if keep_parts else 0)
    manifest["updated_at"] = now()
    write_json(_manifest_path(folder), manifest)
    return manifest


def _export_folder(c, stem):
    if not NAME.match(stem or "") or stem.startswith("."):
        raise ValueError("Nombre de exportación no válido.")
    root = (c["out"] / FOLDER).resolve()
    folder = (root / stem).resolve()
    if folder.parent != root or not folder.is_dir():
        raise FileNotFoundError("Esa exportación no existe.")
    return folder


def list_exports(c):
    root = c["out"] / FOLDER
    items = []
    if root.is_dir():
        for folder in sorted(root.iterdir()):
            manifest = read_json(folder / "manifest.json") if folder.is_dir() else None
            if not manifest:
                continue
            files = ([manifest["joined"]["file"]] if manifest.get("joined") else []) + [p["file"] for p in manifest["parts"]]
            items.append({"stem": manifest["stem"], "obra": manifest.get("obra"), "view": manifest.get("view"),
                          "view_label": manifest.get("view_label"), "status": manifest.get("status"),
                          "message": manifest.get("message"), "updated_at": manifest.get("updated_at"),
                          "options": manifest.get("options"), "summary": manifest.get("summary"),
                          "files": [{"file": f, "bytes": (folder / f).stat().st_size} for f in files
                                    if (folder / f).is_file()],
                          "total_bytes": sum((folder / f).stat().st_size for f in files if (folder / f).is_file())})
    items.sort(key=lambda i: i.get("updated_at") or "", reverse=True)
    return items


def delete_export(c, stem):
    folder = _export_folder(c, stem)
    freed = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
    shutil.rmtree(folder)
    return {"deleted": stem, "freed_bytes": freed}


# --- Trabajo en segundo plano para el visor --------------------------------------------


class Job:
    """Una exportación a la vez por colección; el visor consulta el avance."""

    def __init__(self):
        self.lock = threading.Lock()
        self.thread = None
        self.cancel = threading.Event()
        self.status = {"state": "libre"}

    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, c, raw, join=False):
        with self.lock:
            if self.running():
                raise ValueError("Ya hay una exportación en curso; espera a que termine o cancélala.")
            plan = select(c, raw)
            if plan["summary"]["frames"] > WEB_MAX_FRAMES:
                raise ValueError(f"Son {plan['summary']['frames']} cuadros; desde el visor el máximo es {WEB_MAX_FRAMES}. "
                                 "Sube el espaciado entre fotos, acorta el rango o usa `obra timelapse`.")
            if plan["summary"]["frames"] < 2:
                raise ValueError("Hacen falta al menos 2 fotos útiles en esa vista y rango para armar un video.")
            self.cancel = threading.Event()
            self.status = {"state": "en_curso", "stem": plan["stem"], "frame": 0, "frames": plan["summary"]["frames"],
                           "started_at": now()}

            def progress(done, total):
                self.status = {**self.status, "frame": done, "frames": total}

            def work():
                try:
                    result = export(c, raw, self.cancel, progress, join)
                    self.status = {**self.status, "state": result["status"], "message": result.get("message"),
                                   "finished_at": now()}
                except Exception as exc:  # noqa: BLE001 - el error se muestra en el visor
                    self.status = {**self.status, "state": "error", "message": str(exc), "finished_at": now()}

            self.thread = threading.Thread(target=work, name="obra-timelapse", daemon=True)
            self.thread.start()
            return dict(self.status)


def _bool(value):
    return value in (True, "true", "1", 1)


def register(app, config):
    """Rutas del timelapse; se montan también bajo /maquinaria con su propia configuración."""
    from fastapi import HTTPException
    from fastapi.responses import FileResponse, JSONResponse
    from pydantic import BaseModel, Field

    no_store = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    job = Job()

    class Request(BaseModel):
        date_from: str | None = None
        date_to: str | None = None
        view: str | None = None
        fps: int | None = Field(default=None, ge=1, le=60)
        width: int | None = Field(default=None, ge=160, le=3840)
        part_frames: int | None = Field(default=None, ge=2, le=100000)
        every_minutes: float | None = Field(default=None, ge=0)
        max_frames: int | None = Field(default=None, ge=2)
        boxes: bool = False
        work_state: bool = False
        classes: list[str] | None = None
        include_filtered: bool = False
        include_night: bool = False
        only_machines: bool = False
        rotation: int | None = None
        join: bool = False

    @app.get("/api/timelapse")
    def plan(date_from: str | None = None, date_to: str | None = None, view: str | None = None,
             fps: int | None = None, every_minutes: float | None = None, max_frames: int | None = None,
             boxes: bool = False, work_state: bool = False, classes: str | None = None,
             include_filtered: bool = False, include_night: bool = False, only_machines: bool = False,
             part_frames: int | None = None, width: int | None = None):
        raw = {"date_from": date_from, "date_to": date_to, "view": view, "fps": fps, "every_minutes": every_minutes,
               "max_frames": max_frames, "boxes": boxes, "work_state": work_state,
               "classes": [v for v in (classes or "").split(",") if v] or None, "include_filtered": include_filtered,
               "include_night": include_night, "only_machines": only_machines, "part_frames": part_frames,
               "width": width}
        c = config()
        value = public(select(c, raw))
        value["web_max_frames"] = WEB_MAX_FRAMES
        value["job"] = job.status
        value["exports"] = list_exports(c)
        return JSONResponse(value, headers=no_store)

    @app.post("/api/timelapse")
    def start(request: Request):
        raw = request.model_dump(exclude={"join"})
        return JSONResponse(job.start(config(), raw, request.join), status_code=202, headers=no_store)

    @app.get("/api/timelapse/job")
    def status():
        return JSONResponse(job.status, headers=no_store)

    @app.post("/api/timelapse/cancel")
    def cancel():
        if job.running():
            job.cancel.set()
        return JSONResponse(job.status, headers=no_store)

    @app.get("/api/timelapse/exports")
    def exports():
        return JSONResponse(list_exports(config()), headers=no_store)

    @app.get("/api/timelapse/exports/{stem}/{name}")
    def download(stem: str, name: str):
        c = config()
        try:
            folder = _export_folder(c, stem)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        if not NAME.match(name) or not name.endswith(".mp4"):
            raise HTTPException(404, "Archivo no encontrado.")
        path = folder / name
        if not path.is_file():
            raise HTTPException(404, "Archivo no encontrado.")
        return FileResponse(path, media_type="video/mp4", filename=name, headers=no_store)

    @app.delete("/api/timelapse/exports/{stem}")
    def remove(stem: str):
        if job.running() and job.status.get("stem") == stem:
            raise ValueError("Esa exportación está en curso; cancélala antes de borrarla.")
        try:
            return JSONResponse(delete_export(config(), stem), headers=no_store)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc


def run_cli(c, raw, join=False, dry_run=False, log=None):
    """Comando `obra timelapse`: muestra el plan o genera las partes del video."""
    plan = select(c, raw)
    if dry_run:
        value = public(plan)
        return {k: value[k] for k in ("obra", "view", "view_label", "views", "summary", "options", "work_state", "stem")}

    def progress(done, total):
        if log and (done == total or done % 50 == 0):
            log(f"{done}/{total} cuadros")

    result = export(c, raw, progress=progress, join=join)
    return {k: result.get(k) for k in ("status", "message", "folder", "parts", "joined", "total_bytes", "summary",
                                       "encoded_frames")}
