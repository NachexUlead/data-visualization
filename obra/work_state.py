"""¿La draga trabaja o está parada? Estado aproximado por foto a partir de fotos seguidas.

Para cada caja de draga de la corrida activa se mira la misma zona de la imagen (la caja
ampliada un poco) en las fotos vecinas de la misma cámara y del mismo día: hasta
``window`` fotos antes y ``window`` después, siempre que entre una y otra no pase más de
``max_gap_minutes``. Se compara cada par de fotos consecutivas de esa ventana:

- Cada recorte se pasa a gris, se suaviza y se normaliza (media 0, desviación 1), así que
  un cambio parejo de luz no cuenta como movimiento.
- El cambio del par es la fracción de píxeles del recorte que cambian más de una
  desviación, menos el cambio "de fondo" de toda la foto (la mediana de 8×8 bloques).
  Si el fondo cambia demasiado (cámara movida, nube, encendido de luces), el par no sirve.
- La draga está **trabajando** si la mediana baja de esos cambios supera
  ``change_threshold``; si no, está **parada**. La mediana baja hace que un carro o una
  persona que pasa por delante en una sola foto no convierta una draga quieta en activa.
- **Sin dato** cuando no hay fotos vecinas cerca (hueco grande), cuando la foto es mala
  (negra, blanca o sin contraste) o cuando todos los pares quedaron descartados.

No se usa la distancia de embedding DINOv2 del buscador: ese modelo está hecho para
reconocer la misma máquina aunque cambie de postura, que es justo lo contrario de lo que
hace falta aquí. Es una estimación: una draga quieta con tráfico constante delante puede
salir como trabajando, y una que trabaja fuera de su caja (brazo tapado) como parada.

El resultado se guarda en ``work-state.json`` dentro de la carpeta de resultados y solo
vale para la corrida de detección con la que se calculó (misma firma y misma muestra).
"""
from collections import defaultdict
from datetime import datetime
from statistics import median

from .analysis import active_run, inventory, sample_context
from .sources import open_source
from .storage import now, read_json, write_json

METHOD = "pixel-window-v1"
STATES = ("trabajando", "parada", "sin_dato")
REASONS = {
    "cambia": "La zona de la máquina cambia entre fotos seguidas.",
    "quieta": "La zona de la máquina casi no cambia entre fotos seguidas.",
    "sin_vecinas": "No hay fotos de la misma cámara lo bastante cerca para comparar.",
    "foto_mala": "La foto está demasiado oscura, blanca o sin contraste.",
    "fondo_cambia": "Toda la foto cambia entre una y otra (cámara movida o cambio fuerte de luz).",
    "sin_leer": "No se pudo leer la foto o una vecina.",
}
DEFAULTS = {"classes": ["draga"], "margin": .15, "change_threshold": .15, "window": 2,
            "max_gap_minutes": None, "background_limit": .35, "dark_limit": 20, "bright_limit": 245,
            "flat_limit": 6, "frame_width": 320}
DEFAULT_GAP_MINUTES = 30
CROP = 32          # lado del recorte normalizado
GRID = 8           # bloques por lado para el cambio de fondo
Z_SCALE = 32       # 1 desviación = 32 niveles; un cambio > 32 es "cambió"


def options(c):
    raw = c.get("work_state") or {}
    if not isinstance(raw, dict):
        raise ValueError("work_state debe ser un objeto.")
    o = {**DEFAULTS, **raw}
    checks = {"margin": (0, 1), "change_threshold": (0, 1), "background_limit": (0, 1), "dark_limit": (0, 255),
              "bright_limit": (0, 255), "flat_limit": (0, 128), "window": (1, 5), "frame_width": (64, 2048)}
    for name, (low, high) in checks.items():
        value = o[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"work_state: {name} debe ser un número entre {low} y {high}.")
    if o["max_gap_minutes"] is not None and not (isinstance(o["max_gap_minutes"], (int, float)) and 1 <= o["max_gap_minutes"] <= 720):
        raise ValueError("work_state: max_gap_minutes debe estar entre 1 y 720.")
    if not isinstance(o["classes"], list) or not o["classes"] or not all(isinstance(v, str) and v for v in o["classes"]):
        raise ValueError("work_state: classes debe ser una lista de clases.")
    o["window"] = int(o["window"])
    o["frame_width"] = int(o["frame_width"])
    return o


def _moment(entry):
    try:
        return datetime.fromisoformat(entry["captured_at"]) if entry.get("captured_at") else None
    except ValueError:
        return None


def camera_sequences(entries):
    """Fotos con hora agrupadas por cámara (carpeta) y día, en orden."""
    groups = defaultdict(list)
    for entry in entries:
        moment = _moment(entry)
        if moment:
            groups[(entry.get("folder_hint") or ".", moment.date())].append((moment, entry))
    return {key: sorted(value, key=lambda item: (item[0], item[1]["id"])) for key, value in groups.items()}


def auto_gap_minutes(sequences):
    """2,5 veces el intervalo típico (mediana) de la cámara, entre 10 y 180 minutos."""
    per_camera = defaultdict(list)
    for (camera, _), photos in sequences.items():
        for (a, _), (b, _) in zip(photos, photos[1:]):
            seconds = (b - a).total_seconds()
            if seconds > 0:
                per_camera[camera].append(seconds / 60)
    # Con menos de 3 intervalos no hay un ritmo confiable; se usa el valor por omisión (30 min).
    return {camera: min(180.0, max(10.0, 2.5 * median(gaps))) for camera, gaps in per_camera.items() if len(gaps) >= 3}


class Frames:
    """Lee cada foto una sola vez, en gris y reducida, con su control de calidad."""

    def __init__(self, c, o):
        self.c, self.o, self.cache = c, o, {}

    def get(self, entry):
        if entry["id"] not in self.cache:
            self.cache[entry["id"]] = self._load(entry)
        return self.cache[entry["id"]]

    def _load(self, entry):
        from PIL import Image, ImageOps, ImageStat

        try:
            with open_source(self.c, entry) as (source, sha), Image.open(source) as raw:
                image = ImageOps.exif_transpose(raw).convert("L")
        except Exception:  # noqa: BLE001 - una foto ilegible es "sin dato", no un error del lote
            return None
        width = min(self.o["frame_width"], image.width)
        height = max(1, round(image.height * width / image.width))
        small = image.resize((width, height), Image.Resampling.BILINEAR)
        stat = ImageStat.Stat(small)
        mean, std = stat.mean[0], stat.stddev[0]
        bad = mean < self.o["dark_limit"] or mean > self.o["bright_limit"] or std < self.o["flat_limit"]
        return {"image": small, "size": image.size, "bad": bad}


def _normalized(image):
    from PIL import ImageFilter, ImageStat

    blurred = image.filter(ImageFilter.GaussianBlur(1))
    stat = ImageStat.Stat(blurred)
    mean, std = stat.mean[0], max(stat.stddev[0], 4.0)
    return blurred.point(lambda v: max(0, min(255, round(128 + (v - mean) / std * Z_SCALE))))


def _changed_fraction(a, b):
    from PIL import ImageChops

    histogram = ImageChops.difference(a, b).histogram()
    total = sum(histogram)
    return sum(histogram[Z_SCALE + 1:]) / total if total else 0.0


def _background(a, b):
    """Mediana del cambio en bloques de toda la foto: el "ruido" normal entre dos fotos."""
    na, nb = _normalized(a), _normalized(b)
    width, height = na.size
    values = []
    for i in range(GRID):
        for j in range(GRID):
            box = (i * width // GRID, j * height // GRID, (i + 1) * width // GRID, (j + 1) * height // GRID)
            if box[2] > box[0] and box[3] > box[1]:
                values.append(_changed_fraction(na.crop(box), nb.crop(box)))
    return median(values) if values else 0.0


def _region(box, size, margin):
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    x1, x2 = max(0.0, x1 - w * margin), min(1.0, x2 + w * margin)
    y1, y2 = max(0.0, y1 - h * margin), min(1.0, y2 + h * margin)
    width, height = size
    left, top = int(x1 * width), int(y1 * height)
    right, bottom = max(left + 1, round(x2 * width)), max(top + 1, round(y2 * height))
    return left, top, right, bottom


def pair_change(a, b, region):
    """Cambio de la zona entre dos fotos menos el cambio de fondo. Devuelve (cambio, fondo)."""
    from PIL import Image

    crop_a = a.crop(region).resize((CROP, CROP), Image.Resampling.BILINEAR)
    crop_b = b.crop(region).resize((CROP, CROP), Image.Resampling.BILINEAR)
    local = _changed_fraction(_normalized(crop_a), _normalized(crop_b))
    background = _background(a, b)
    return max(0.0, local - background), background


def _lower_median(values):
    ordered = sorted(values)
    return ordered[(len(ordered) - 1) // 2]


def window_for(sequence, index, steps, max_gap_seconds):
    """Hasta `steps` fotos antes y después, sin saltar huecos mayores que el máximo."""
    before, after = [], []
    i = index
    while i > 0 and len(before) < steps and (sequence[i][0] - sequence[i - 1][0]).total_seconds() <= max_gap_seconds:
        i -= 1
        before.insert(0, sequence[i][1])
    i = index
    while i + 1 < len(sequence) and len(after) < steps and (sequence[i + 1][0] - sequence[i][0]).total_seconds() <= max_gap_seconds:
        i += 1
        after.append(sequence[i][1])
    return before, after


def box_state(frames, current, before, after, box, o):
    """Estado de una caja con sus fotos vecinas ya elegidas."""
    frame = frames.get(current)
    if frame is None:
        return {"state": "sin_dato", "reason": "sin_leer", "pairs": []}
    if frame["bad"]:
        return {"state": "sin_dato", "reason": "foto_mala", "pairs": []}
    chain = []
    for entry in before + [current] + after:
        other = frames.get(entry)
        if other is None or other["bad"] or other["size"] != frame["size"]:
            continue
        chain.append((entry, other))
    if len(chain) < 2:
        return {"state": "sin_dato", "reason": "sin_vecinas", "pairs": []}
    region = _region(box, frame["image"].size, o["margin"])
    pairs, usable = [], []
    # Todos los pares de la ventana, no solo los seguidos: así un camión que tapa la
    # máquina en una sola foto queda en minoría y no la convierte en "trabajando".
    for i, (ea, fa) in enumerate(chain):
        for eb, fb in chain[i + 1:]:
            change, background = pair_change(fa["image"], fb["image"], region)
            ok = background <= o["background_limit"]
            pairs.append({"from": ea["id"], "to": eb["id"], "change": round(change, 4),
                          "background": round(background, 4), "used": ok})
            if ok:
                usable.append(change)
    if not usable:
        return {"state": "sin_dato", "reason": "fondo_cambia", "pairs": pairs}
    score = _lower_median(usable)
    working = score >= o["change_threshold"]
    return {"state": "trabajando" if working else "parada", "reason": "cambia" if working else "quieta",
            "score": round(score, 4), "pairs": pairs}


def compute(c):
    """Comando `obra work-state`: calcula y guarda el estado de cada draga de la corrida activa."""
    o = options(c)
    sample, _ = sample_context(c)
    run = active_run(c, sample)
    if not run:
        raise ValueError("Ejecuta la detección antes de calcular si las máquinas trabajan.")
    inv = inventory(c)
    entries = inv.get("entries", [])
    sequences = camera_sequences(entries)
    gaps = auto_gap_minutes(sequences)
    position = {}
    for key, photos in sequences.items():
        for i, (_, entry) in enumerate(photos):
            position[entry["id"]] = (key, i)
    by_id = {e["id"]: e for e in entries}
    frames = Frames(c, o)
    images, counts = {}, {state: 0 for state in STATES}
    order = sorted(run["images"], key=lambda i: (str(position.get(i, ("~",))[0]), position.get(i, (None, 0))[1], i))
    for image_id in order:
        result = run["images"][image_id]
        targets = [b for b in result.get("boxes", []) if b["class"] in o["classes"]]
        if not targets or image_id not in by_id:
            continue
        entry = by_id[image_id]
        if image_id in position:
            key, index = position[image_id]
            camera = key[0]
            limit = (o["max_gap_minutes"] or gaps.get(camera, DEFAULT_GAP_MINUTES)) * 60
            before, after = window_for(sequences[key], index, o["window"], limit)
        else:
            before, after = [], []
        boxes = {}
        for box in targets:
            value = box_state(frames, entry, before, after, box["box"], o)
            boxes[box["id"]] = {"class": box["class"], **value}
            counts[value["state"]] += 1
        images[image_id] = {"source_sha256": result.get("source_sha256"), "boxes": boxes}
        # Libera memoria: solo hacen falta las fotos de la ventana actual.
        keep = {e["id"] for e in before + after} | {image_id}
        for old in [k for k in frames.cache if k not in keep]:
            del frames.cache[old]
    value = {"method": METHOD, "signature": run["signature"], "sample_id": run["sample_id"],
             "generated_at": now(), "parameters": {k: o[k] for k in DEFAULTS},
             "auto_gap_minutes": {k: round(v, 1) for k, v in sorted(gaps.items())},
             "boxes": counts, "images": images}
    write_json(c["out"] / "work-state.json", value)
    return value


def load(c, run_signature, sample_id):
    """Estado guardado, solo si corresponde a la corrida activa. (datos, aviso)."""
    path = c["out"] / "work-state.json"
    if not path.exists():
        return None, "Sin calcular: ejecuta `obra work-state` para saber si la draga trabaja o está parada."
    data = read_json(path, {})
    if data.get("method") != METHOD or data.get("signature") != run_signature or data.get("sample_id") != sample_id:
        return None, "Desactualizado: la detección cambió; vuelve a ejecutar `obra work-state`."
    return data, None


def photo_state(states):
    """Una foto con varias dragas: trabaja si alguna trabaja; parada si alguna está parada."""
    for state in STATES:
        if state in states:
            return state
    return None
