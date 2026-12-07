"""Mapa de calor de uso del terreno: dónde se pararon las dragas y vagonetas.

Solo lee las detecciones ya guardadas de la corrida activa (no corre el detector).
Para una vista de cámara y un rango de fechas, cada foto procesada marca las celdas
que cubren sus cajas (una vez por foto, aunque haya varias cajas encima). El valor de
cada celda es el porcentaje de fotos procesadas en las que estuvo ocupada.

Las cajas descartadas por ``detection_filters`` no cuentan, igual que en la línea de
tiempo, salvo con ``include_filtered``. Una caja es un rectángulo alrededor de la
máquina: el mapa muestra dónde estuvo, no la huella exacta sobre el suelo.
"""
from datetime import date as Date
from datetime import datetime
from io import BytesIO

from .activity import MACHINE_CLASSES

GRID_COLUMNS = 96
NO_VIEW = "sin-vista"
ALL_PHOTOS = ""
# Escala secuencial de un solo tono (azul claro a oscuro), de la paleta de referencia.
RAMP = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
CLASS_LABELS = {"draga": "dragas", "vagoneta": "vagonetas"}


def _day(value, name):
    if value in (None, ""):
        return None
    try:
        return Date.fromisoformat(value).isoformat()
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} debe ser una fecha AAAA-MM-DD.") from exc


def _hour(entry):
    try:
        return datetime.fromisoformat(entry["captured_at"]).hour if entry.get("captured_at") else None
    except ValueError:
        return None


def _view_label(view_id, views):
    if view_id == ALL_PHOTOS:
        return "Todas las fotos"
    if view_id == NO_VIEW:
        return "Fotos sin vista asignada"
    view = next((v for v in views if v["id"] == view_id), None)
    return view["description"] if view and view.get("description") else view_id


def _cells(box, columns, rows):
    x1, y1, x2, y2 = (min(1.0, max(0.0, v)) for v in box)
    c1, c2 = int(x1 * columns), min(columns - 1, int(x2 * columns - 1e-9))
    r1, r2 = int(y1 * rows), min(rows - 1, int(y2 * rows - 1e-9))
    return ((r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1))


def heatmap_for(c, date_from=None, date_to=None, classes=None, view=None, include_filtered=False,
                min_score=None, reference=None):
    """Calcula el mapa de una vista. Devuelve la rejilla y lo necesario para dibujarlo."""
    from .api import timeline_for

    first, last = _day(date_from, "date_from"), _day(date_to, "date_to")
    if first and last and first > last:
        raise ValueError("date_from no puede ser posterior a date_to.")
    if min_score is not None and not 0 <= min_score <= 1:
        raise ValueError("min_score debe estar entre 0 y 1.")
    timeline = timeline_for(c)
    detection = timeline["detection"]
    parameters = (detection or {}).get("parameters", {})
    model_classes = parameters.get("classes") or ([parameters["class"]] if parameters.get("class") else [])
    available = [name for name in MACHINE_CLASSES if name in model_classes]
    wanted = list(available) if not classes else [name for name in MACHINE_CLASSES if name in classes]
    unknown = sorted(set(classes or []) - set(available))
    if unknown:
        raise ValueError(f"Clase sin detecciones en esta colección: {', '.join(unknown)}.")
    threshold = max((v for v in (min_score, parameters.get("confidence")) if v is not None), default=None)
    filters = (detection or {}).get("filters") or {}
    configured = bool(filters.get("configured"))
    views_config = filters.get("views") or []
    results = (detection or {}).get("images", {})

    # Fotos procesadas dentro del rango, agrupadas por vista de cámara.
    groups = {}
    for entry in timeline["inventory"]["entries"]:
        result = results.get(entry["id"])
        day = entry.get("captured_date")
        if result is None or ((first or last) and not day):
            continue
        if (first and day < first) or (last and day > last):
            continue
        key = (result.get("view_id") or NO_VIEW) if configured else ALL_PHOTOS
        groups.setdefault(key, []).append((entry, result))

    options = [{"id": key, "label": _view_label(key, views_config), "photos": len(items)}
               for key, items in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))]
    if view is None:
        view = options[0]["id"] if options else (ALL_PHOTOS if not configured else None)
    elif view not in groups and options:
        raise ValueError(f"La vista «{view}» no tiene fotos procesadas en ese rango.")
    items = sorted(groups.get(view, []), key=lambda pair: (pair[0].get("captured_at") or "", pair[0]["id"]))

    def kept(box):
        if box["class"] not in wanted or (threshold is not None and box["score"] < threshold):
            return False
        return include_filtered or box.get("filter", {}).get("status", "kept") == "kept"

    per_photo = [(entry, [b for b in result["boxes"] if kept(b)]) for entry, result in items]
    ref = _reference(per_photo, reference)
    width, height = (ref.get("width"), ref.get("height")) if ref else (None, None)
    columns = GRID_COLUMNS
    rows = max(1, round(columns * (height / width))) if width and height else round(columns * 3 / 4)
    grid = [[0] * columns for _ in range(rows)]
    by_class = {name: {"photos": 0, "boxes": 0} for name in wanted}
    with_machines = 0
    for entry, boxes in per_photo:
        if boxes:
            with_machines += 1
        covered = set()
        for box in boxes:
            covered.update(_cells(box["box"], columns, rows))
            by_class[box["class"]]["boxes"] += 1
        for name in {b["class"] for b in boxes}:
            by_class[name]["photos"] += 1
        for r, col in covered:
            grid[r][col] += 1

    processed = len(per_photo)
    peak = max((v for row in grid for v in row), default=0)
    hot = None
    if peak:
        r, col = next((r, col) for r, row in enumerate(grid) for col, v in enumerate(row) if v == peak)
        hot = {"x": round((col + .5) / columns, 4), "y": round((r + .5) / rows, 4)}
    zone = next((v.get("zone") for v in views_config if v["id"] == view), None)
    dates = [e.get("captured_date") for e, _ in per_photo if e.get("captured_date")]
    return {
        "obra": _obra(c, timeline["inventory"]),
        "view": view,
        "view_label": _view_label(view, views_config) if view is not None else None,
        "views": options,
        "classes": wanted,
        "available_classes": available,
        "detection_available": detection is not None,
        "parameters": {"date_from": first, "date_to": last, "min_score": threshold,
                       "include_filtered": include_filtered, "filters_configured": configured,
                       "rotation": 180 if parameters.get("rotation") == 180 else 0,
                       "weights_name": parameters.get("weights_name")},
        "summary": {
            "processed_photos": processed,
            "photos_with_machines": with_machines,
            "first_day": min(dates) if dates else None,
            "last_day": max(dates) if dates else None,
            "peak_photos": peak,
            "peak_percent": round(100 * peak / processed, 1) if processed else 0,
            "hotspot": hot,
            "by_class": by_class,
        },
        "reference": ref and {k: ref[k] for k in ("id", "path", "captured_at", "machines")},
        "zone": zone,
        "grid": {"columns": columns, "rows": rows, "counts": grid},
        "_reference_entry": ref and ref["entry"],
    }


def _obra(c, inv):
    from .daily_report import obra_name
    return obra_name(c, inv)


def _reference(per_photo, wanted_id):
    """Foto de fondo: la pedida, o una de día con pocas máquinas cerca del centro del rango."""
    if not per_photo:
        return None
    if wanted_id:
        pick = next(((e, b) for e, b in per_photo if e["id"] == wanted_id), None)
        if pick is None:
            raise ValueError("La foto de referencia no está entre las fotos procesadas de esa vista y rango.")
    else:
        middle = len(per_photo) / 2

        def rank(pair):
            index, (entry, boxes) = pair
            hour = _hour(entry)
            daylight = hour is not None and 9 <= hour <= 15
            return (not daylight, len(boxes), abs(index - middle))

        pick = min(enumerate(per_photo), key=rank)[1]
    entry, boxes = pick
    return {"id": entry["id"], "path": entry.get("path"), "captured_at": entry.get("captured_at"),
            "machines": len(boxes), "width": entry.get("width"), "height": entry.get("height"), "entry": entry}


def public(value):
    return {k: v for k, v in value.items() if not k.startswith("_")}


def _rgb(hex_color):
    return tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))


def _ramp(t):
    """t en 0..1 sobre la escala azul, interpolando entre pasos."""
    t = min(1.0, max(0.0, t))
    position = t * (len(RAMP) - 1)
    i = min(len(RAMP) - 2, int(position))
    a, b = _rgb(RAMP[i]), _rgb(RAMP[i + 1])
    f = position - i
    return tuple(round(a[k] + (b[k] - a[k]) * f) for k in range(3))


def _font(size, bold=False):
    from PIL import ImageFont
    for name in (("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
                 ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _date_text(value):
    if not value:
        return "?"
    y, m, d = value.split("-")
    return f"{d}/{m}/{y}"


def render_png(c, value, rotation=None, width=1280):
    """Dibuja el mapa sobre la foto de referencia y añade una leyenda legible al compartir."""
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

    from .sources import open_source

    entry = value.get("_reference_entry")
    columns, rows = value["grid"]["columns"], value["grid"]["rows"]
    if entry:
        with open_source(c, entry) as (source, _sha), Image.open(source) as raw:
            photo = ImageOps.exif_transpose(raw).convert("RGB")
    else:
        photo = Image.new("RGB", (columns * 10, rows * 10), (60, 60, 60))
    photo.thumbnail((width, width))
    w, h = photo.size
    # Foto en gris y aclarada: el color queda solo en el dato y «más oscuro = más uso» se lee bien.
    gray = ImageEnhance.Contrast(ImageOps.grayscale(photo).convert("RGB")).enhance(.8)
    base = Image.blend(gray, Image.new("RGB", gray.size, (255, 255, 255)), .45)

    processed = value["summary"]["processed_photos"]
    peak = value["summary"]["peak_photos"]
    small = Image.new("L", (columns, rows))
    if peak:
        small.putdata([round(255 * v / peak) for row in value["grid"]["counts"] for v in row])
    intensity = small.resize((w, h), Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(max(1, w / columns / 2)))
    lut = [_ramp(i / 255) for i in range(256)]
    color = intensity.convert("P")
    color.putpalette([channel for rgb in lut for channel in rgb])
    color = color.convert("RGB")
    alpha = intensity.point(lambda v: 0 if v < 6 else min(235, 130 + v // 2))
    image = Image.composite(color, base, alpha)
    draw = ImageDraw.Draw(image)
    if value.get("zone"):
        draw.line([(x * w, y * h) for x, y in value["zone"] + value["zone"][:1]], fill=(70, 70, 70), width=2)
    if rotation is None:
        rotation = value["parameters"]["rotation"]
    if rotation == 180:
        image = image.rotate(180)

    # Leyenda debajo de la foto.
    pad, scale = 24, max(1.0, w / 1280)
    title_font, text_font, small_font = _font(round(26 * scale), True), _font(round(18 * scale)), _font(round(15 * scale))
    band = round(150 * scale)
    canvas = Image.new("RGB", (w, h + band), (255, 255, 255))
    canvas.paste(image, (0, 0))
    draw = ImageDraw.Draw(canvas)
    ink, muted = (26, 26, 26), (90, 90, 90)
    names = " y ".join(CLASS_LABELS.get(name, name) for name in value["classes"]) or "maquinaria"
    s = value["summary"]
    first, last = value["parameters"]["date_from"] or s["first_day"], value["parameters"]["date_to"] or s["last_day"]
    y = h + round(14 * scale)
    draw.text((pad, y), f"Uso del terreno · {names}", font=title_font, fill=ink)
    y += round(36 * scale)
    draw.text((pad, y), f"{value['obra']} · {value['view_label']} · {_date_text(first)} a {_date_text(last)}",
              font=text_font, fill=ink)
    y += round(28 * scale)
    filtered = "sin cajas filtradas" if value["parameters"]["filters_configured"] and not value["parameters"]["include_filtered"] else "todas las cajas"
    draw.text((pad, y), f"{processed} fotos procesadas · {s['photos_with_machines']} con maquinaria · {filtered}",
              font=small_font, fill=muted)
    y += round(24 * scale)
    draw.text((pad, y), "Color: % de fotos con una máquina en ese punto. Las cajas rodean la máquina; no es su huella exacta.",
              font=small_font, fill=muted)
    # Barra de color 0 → máximo.
    bar_w, bar_h = round(260 * scale), round(16 * scale)
    bx, by = w - pad - bar_w, h + round(22 * scale)
    for i in range(bar_w):
        draw.line([(bx + i, by), (bx + i, by + bar_h)], fill=_ramp(i / max(1, bar_w - 1)))
    draw.text((bx, by + bar_h + 6), "0 %", font=small_font, fill=muted)
    top = f"{s['peak_percent']:.1f} %".replace(".", ",")
    draw.text((bx + bar_w, by + bar_h + 6), top, font=small_font, fill=muted, anchor="ra")
    draw.text((bx, by + bar_h + round(30 * scale)), "máximo en una celda", font=small_font, fill=muted)
    out = BytesIO()
    canvas.save(out, format="PNG", optimize=True)
    return out.getvalue()


def _classes_param(value):
    if not value:
        return None
    names = [v.strip() for v in value.split(",") if v.strip()]
    return names or None


def register(app, config):
    """Rutas de solo lectura; se montan también bajo /maquinaria con su propia configuración."""
    from fastapi.responses import JSONResponse, Response

    no_store = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

    def build(date_from, date_to, classes, view, include_filtered, min_score, reference):
        return heatmap_for(config(), date_from, date_to, _classes_param(classes), view, include_filtered,
                           min_score, reference)

    @app.get("/api/heatmap")
    def heatmap(date_from: str | None = None, date_to: str | None = None, classes: str | None = None,
                view: str | None = None, include_filtered: bool = False, min_score: float | None = None,
                reference: str | None = None):
        return JSONResponse(public(build(date_from, date_to, classes, view, include_filtered, min_score, reference)),
                            headers=no_store)

    @app.get("/api/heatmap.png")
    def heatmap_png(date_from: str | None = None, date_to: str | None = None, classes: str | None = None,
                    view: str | None = None, include_filtered: bool = False, min_score: float | None = None,
                    reference: str | None = None, rotation: int | None = None):
        if rotation not in (None, 0, 180):
            raise ValueError("rotation debe ser 0 o 180.")
        c = config()
        value = heatmap_for(c, date_from, date_to, _classes_param(classes), view, include_filtered, min_score, reference)
        name = "mapa-calor-" + (value["view"] or "obra") + (f"-{date_from or ''}_{date_to or ''}" if date_from or date_to else "")
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in name)
        return Response(render_png(c, value, rotation), media_type="image/png",
                        headers={**no_store, "Content-Disposition": f'inline; filename="{safe}.png"'})


def run_cli(c, date_from=None, date_to=None, classes=None, view=None, include_filtered=False,
            output=None, rotation=None):
    """Comando `obra heatmap`: escribe el PNG y un JSON con las cifras."""
    from pathlib import Path

    from .storage import write_json

    value = heatmap_for(c, date_from, date_to, classes, view, include_filtered)
    folder = Path(output) if output else c["out"] / "mapas-calor"
    folder.mkdir(parents=True, exist_ok=True)
    stem = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in
                   f"mapa-calor-{value['view'] or 'obra'}-{date_from or 'inicio'}_{date_to or 'fin'}")
    png = folder / f"{stem}.png"
    png.write_bytes(render_png(c, value, rotation))
    data = public(value)
    data.pop("grid")
    write_json(folder / f"{stem}.json", data)
    return {"png": str(png), "json": str(folder / f"{stem}.json"), "view": value["view"],
            "summary": value["summary"], "views": value["views"]}
