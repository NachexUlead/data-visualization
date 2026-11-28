"""¿La draga trabaja o está parada? Estado aproximado por foto a partir de fotos seguidas.

Para cada caja de draga de la corrida activa se mira la misma zona de la imagen (la caja
ampliada un poco) en las fotos vecinas de la misma cámara y del mismo día: hasta
``window`` fotos antes y ``window`` después, siempre que entre una y otra no pase más de
``max_gap_minutes``. Se comparan todos los pares de fotos de esa ventana:

- Cada recorte se pasa a gris, se suaviza y se normaliza (media 0, desviación 1), así que
  un cambio parejo de luz no cuenta como movimiento.
- El cambio del par es la fracción de píxeles **de la silueta** (la caja de la draga, unida
  con sus cajas en las vecinas) que cambian más de una desviación, menos el cambio "de
  fondo" de toda la foto (la mediana de 8×8 bloques). Si el fondo cambia demasiado (cámara
  movida, nube, encendido de luces), el par no sirve.
- La draga está **trabajando** si la mediana baja de esos cambios llega a
  ``change_threshold``; si no, está **parada**. La mediana baja hace que un carro o una
  persona que pasa por delante en una sola foto no convierta una draga quieta en activa.
- **Sin dato** cuando no hay fotos vecinas cerca (hueco grande), cuando la foto es mala
  (negra, blanca o sin contraste) o cuando todos los pares quedaron descartados.

Protección contra el tráfico (versión 2; proeri tiene la calzada justo delante de la obra):

- **Vehículos detectados**: en cada par se tapan los píxeles que caen bajo una caja de
  vagoneta u otra clase que no es draga (de esta corrida o de otras corridas en
  ``traffic_runs``, por ejemplo los carros del registro original) que toque la caja
  ampliada en cualquiera de las dos fotos. Si el vehículo deja ver menos de
  ``min_visible`` de la máquina, el par no sirve; si eso pasa en la mitad de los pares o
  más, un "trabajando" pasa a **sin dato** (motivo ``trafico``).
- **Zona de obra**: si la vista de la foto tiene ``zone`` en ``detection_filters``, los
  píxeles del recorte que caen fuera de ese polígono (la calzada) no cuentan.
- **Cambio fuera de la silueta**: si la mayor parte del cambio cae en el borde ampliado y
  no dentro de la silueta, un "trabajando" pasa a **sin dato** (motivo ``cambio_fuera``):
  lo más probable es algo que pasa al lado, no la máquina.

No se usa la distancia de embedding DINOv2 del buscador: ese modelo está hecho para
reconocer la misma máquina aunque cambie de postura, que es justo lo contrario de lo que
hace falta aquí. Es una estimación: un carro que el detector no marca y que pasa por
dentro de la caja todavía puede hacer que una draga quieta salga trabajando, y una que
trabaja fuera de su caja (brazo tapado) puede salir parada.

El resultado se guarda en ``work-state.json`` dentro de la carpeta de resultados y solo
vale para la corrida de detección con la que se calculó (misma firma y misma muestra).
"""
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

from .analysis import active_run, inventory, sample_context
from .detection_filters import inside, parse_config, view_for
from .passing_vehicles import LAYER as PASSING
from .sources import open_source
from .storage import now, read_json, write_json

METHOD = "pixel-window-v2"
STATES = ("trabajando", "parada", "sin_dato")
REASONS = {
    "cambia": "La zona de la máquina cambia entre fotos seguidas.",
    "quieta": "La zona de la máquina casi no cambia entre fotos seguidas.",
    "sin_vecinas": "No hay fotos de la misma cámara lo bastante cerca para comparar.",
    "foto_mala": "La foto está demasiado oscura, blanca o sin contraste.",
    "fondo_cambia": "Toda la foto cambia entre una y otra (cámara movida o cambio fuerte de luz).",
    "sin_leer": "No se pudo leer la foto o una vecina.",
    "trafico": "Un vehículo detectado toca la zona de la máquina: el cambio puede ser del vehículo.",
    "cambio_fuera": "Lo que cambia está sobre todo alrededor de la máquina, no en ella.",
}
DEFAULTS = {"classes": ["draga"], "margin": .15, "change_threshold": .08, "window": 2,
            "max_gap_minutes": None, "background_limit": .35, "dark_limit": 20, "bright_limit": 245,
            "flat_limit": 6, "frame_width": 320, "traffic_classes": None, "outside_limit": .6,
            "min_visible": .4, "use_zones": True,
            "traffic_runs": [], "use_passing_vehicles": True}
DEFAULT_GAP_MINUTES = 30
VEHICLE_MARGIN = .05   # agranda las cajas de vehículos un 5 % por lado al taparlas
CROP = 32          # lado del recorte normalizado
GRID = 8           # bloques por lado para el cambio de fondo
Z_SCALE = 32       # 1 desviación = 32 niveles; un cambio > 32 es "cambió"


def options(c):
    raw = c.get("work_state") or {}
    if not isinstance(raw, dict):
        raise ValueError("work_state debe ser un objeto.")
    o = {**DEFAULTS, **raw}
    checks = {"margin": (0, 1), "change_threshold": (0, 1), "background_limit": (0, 1), "dark_limit": (0, 255),
              "bright_limit": (0, 255), "flat_limit": (0, 128), "window": (1, 5), "frame_width": (64, 2048),
              "outside_limit": (.3, 1), "min_visible": (0, 1)}
    for name, (low, high) in checks.items():
        value = o[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"work_state: {name} debe ser un número entre {low} y {high}.")
    if o["max_gap_minutes"] is not None and not (isinstance(o["max_gap_minutes"], (int, float)) and 1 <= o["max_gap_minutes"] <= 720):
        raise ValueError("work_state: max_gap_minutes debe estar entre 1 y 720.")
    if not isinstance(o["classes"], list) or not o["classes"] or not all(isinstance(v, str) and v for v in o["classes"]):
        raise ValueError("work_state: classes debe ser una lista de clases.")
    traffic = o["traffic_classes"]
    if traffic is not None and not (isinstance(traffic, list) and all(isinstance(v, str) and v for v in traffic)):
        raise ValueError("work_state: traffic_classes debe ser una lista de clases o null.")
    runs = o["traffic_runs"]
    if not isinstance(runs, list) or not all(isinstance(v, str) and v for v in runs):
        raise ValueError("work_state: traffic_runs debe ser una lista de rutas a run.json.")
    for name in ("use_zones", "use_passing_vehicles"):
        if not isinstance(o[name], bool):
            raise ValueError(f"work_state: {name} debe ser true o false.")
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


def _expanded(box, margin):
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    return [max(0.0, x1 - w * margin), max(0.0, y1 - h * margin), min(1.0, x2 + w * margin), min(1.0, y2 + h * margin)]


def _touches(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _iou(a, b):
    inter = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0


def grid_points(region, size):
    """Centro, en coordenadas normalizadas de la foto, de cada píxel del recorte CROP×CROP."""
    left, top, right, bottom = region
    width, height = size
    return [((left + (i + .5) * (right - left) / CROP) / width, (top + (j + .5) * (bottom - top) / CROP) / height)
            for j in range(CROP) for i in range(CROP)]


def in_boxes(points, boxes):
    return [any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in boxes) for x, y in points]


def zone_mask(points, zone):
    """Píxeles dentro de la zona de obra. Si la zona deja menos de una décima del recorte no se
    usa: la caja ya cae fuera de la obra y el filtro de detecciones la saca de las horas."""
    if zone is None:
        return [True] * len(points)
    mask = [inside(p, zone) for p in points]
    return mask if sum(mask) >= len(points) / 10 else [True] * len(points)


def pair_change(a, b, region, sil=None, valid=None):
    """Cambio de la zona entre dos fotos menos el cambio de fondo.

    Solo cuentan los píxeles `valid` (dentro de la zona de obra y sin vehículo encima). Devuelve
    (cambio, fondo, parte del cambio que cae fuera de la silueta de la máquina)."""
    from PIL import Image, ImageChops

    crop_a = a.crop(region).resize((CROP, CROP), Image.Resampling.BILINEAR)
    crop_b = b.crop(region).resize((CROP, CROP), Image.Resampling.BILINEAR)
    diff = list(ImageChops.difference(_normalized(crop_a), _normalized(crop_b)).tobytes())
    valid = valid or [True] * len(diff)
    sil = sil or [True] * len(diff)
    changed = [d > Z_SCALE and v for d, v in zip(diff, valid)]
    total = sum(changed)
    # El cambio que cuenta es el de la silueta; el del borde solo sirve para avisar.
    inner = sum(ch and si for ch, si in zip(changed, sil))
    local = inner / max(1, sum(v and si for v, si in zip(valid, sil)))
    outside = (total - inner) / total if total else 0.0
    background = _background(a, b)
    return max(0.0, local - background), background, outside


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


def box_state(frames, current, before, after, box, o, context=None):
    """Estado de una caja con sus fotos vecinas ya elegidas.

    `context` (opcional) trae las cajas detectadas por id de foto (`boxes`) y el polígono de
    zona de obra de la vista (`zone`). Sin él, todo el recorte cuenta, como en la versión 1."""
    context = context or {}
    detections = context.get("boxes", {})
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
    expanded = _expanded(box, o["margin"])
    traffic_classes = o.get("traffic_classes")

    def parked(entry, b):
        """Una caja de la capa de vehículos de paso que se monta sobre la máquina y sigue en el
        mismo sitio en la mayoría de las otras fotos no es un vehículo de paso: es la propia
        máquina (YOLO11n a veces ve una excavadora como «truck») o algo estacionado. No se tapa."""
        if _iou(b["box"], box) < .3:
            return False
        others = [e for e, _ in chain if e is not entry]
        same = sum(any(o2.get("class") == PASSING and _iou(o2["box"], b["box"]) >= .6
                       for o2 in detections.get(e["id"], [])) for e in others)
        return bool(others) and same * 2 >= len(others)

    def vehicles(entry):
        """Cajas de vagoneta u otra clase que no es draga que tocan la caja ampliada, un poco
        agrandadas para tapar también la sombra y el borde borroso del vehículo. Las cajas de la
        capa «vehículo de paso» siempre cuentan, salvo las que no se mueven (ver `parked`)."""
        result = []
        for b in detections.get(entry["id"], []):
            if not _touches(b["box"], expanded):
                continue
            if b["class"] == PASSING:
                if not parked(entry, b):
                    result.append(_expanded(b["box"], VEHICLE_MARGIN))
            elif b["class"] in traffic_classes if traffic_classes is not None else b["class"] not in o["classes"]:
                result.append(_expanded(b["box"], VEHICLE_MARGIN))
        return result

    points = grid_points(region, frame["image"].size)
    # Silueta: la caja de la draga más sus cajas en las vecinas (la misma máquina se reconoce
    # porque se solapa con la caja actual). Así el brazo que se mueve sigue "dentro".
    silhouette = [box] + [b["box"] for entry, _ in chain if entry is not current
                          for b in detections.get(entry["id"], [])
                          if b["class"] in o["classes"] and _iou(b["box"], box) >= .3]
    sil = in_boxes(points, silhouette)
    zone = zone_mask(points, context.get("zone"))
    machine = sum(s and z for s, z in zip(sil, zone))
    covered = {entry["id"]: in_boxes(points, v) for entry, _ in chain if (v := vehicles(entry))}
    pairs, usable, outside, hidden = [], [], [], 0
    # Todos los pares de la ventana, no solo los seguidos: así un camión que tapa la
    # máquina en una sola foto queda en minoría y no la convierte en "trabajando".
    for i, (ea, fa) in enumerate(chain):
        for eb, fb in chain[i + 1:]:
            ca, cb = covered.get(ea["id"]), covered.get(eb["id"])
            valid = [z and not ((ca and ca[k]) or (cb and cb[k])) for k, z in enumerate(zone)]
            seen = sum(v and s for v, s in zip(valid, sil))
            if machine and seen < o["min_visible"] * machine:
                # Un vehículo tapa casi toda la máquina en una de las dos fotos: el par no sirve.
                hidden += 1
                pairs.append({"from": ea["id"], "to": eb["id"], "visible": round(seen / machine, 3), "used": False})
                continue
            change, background, out = pair_change(fa["image"], fb["image"], region, sil, valid)
            ok = background <= o["background_limit"]
            pairs.append({"from": ea["id"], "to": eb["id"], "change": round(change, 4),
                          "background": round(background, 4), "outside": round(out, 3),
                          "masked": bool(ca or cb), "used": ok})
            if ok:
                usable.append(change)
                if change >= o["change_threshold"]:
                    outside.append(out)
    extra = {"traffic_photos": sorted(covered)}
    if not usable:
        return {"state": "sin_dato", "reason": "trafico" if hidden else "fondo_cambia", "pairs": pairs, **extra}
    score = _lower_median(usable)
    share = _lower_median(outside) if outside else 0.0
    result = {"score": round(score, 4), "outside_share": round(share, 3), "pairs": pairs, **extra}
    if score < o["change_threshold"]:
        return {"state": "parada", "reason": "quieta", **result}
    if hidden * 2 >= len(pairs):
        # La mayoría de los pares quedaron tapados: los pocos que quedan no bastan para decir
        # que trabaja (pueden ser justo los del vehículo entrando o saliendo).
        return {"state": "sin_dato", "reason": "trafico", **result}
    if share >= o["outside_limit"]:
        return {"state": "sin_dato", "reason": "cambio_fuera", **result}
    return {"state": "trabajando", "reason": "cambia", **result}


def traffic_boxes(c, o, entries):
    """Cajas de otras corridas de detección (por ejemplo, los carros del registro original
    con yolo11n) para las mismas fotos, emparejadas por el SHA-256 del archivo.

    Así un carro que el detector de maquinaria no conoce también se tapa. Devuelve las cajas
    por id de foto de este inventario y la firma de cada corrida usada."""
    by_sha = {e["sha256"]: e["id"] for e in entries if e.get("sha256")}
    result, sources = defaultdict(list), []
    for raw in o["traffic_runs"]:
        path = Path(raw)
        if not path.is_absolute():
            path = c["out"] / path   # relativa a la carpeta de resultados de esta obra
        other = read_json(path)
        if not other:
            raise ValueError(f"work_state: no se encontró la corrida de vehículos {raw}.")
        matched = 0
        for value in other.get("images", {}).values():
            image_id = by_sha.get(value.get("source_sha256"))
            if image_id is None:
                continue
            boxes = [{**b, "id": f"traffic:{b['id']}"} for b in value.get("boxes", []) if b["class"] not in o["classes"]]
            result[image_id].extend(boxes)
            matched += 1
        sources.append({"run": raw, "signature": other.get("signature"), "photos": matched})
    if o.get("use_passing_vehicles", True):
        from .passing_vehicles import load as load_passing
        layer, info = load_passing(c, entries)
        if info:
            for image_id, boxes in layer.items():
                result[image_id].extend({**b, "id": f"paso:{b['id']}"} for b in boxes)
            sources.append({"run": "passing-vehicles.json", "layer": PASSING, "signature": info["signature"],
                            "photos": info["photos"]})
    return {"boxes": dict(result), "sources": sources}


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
    # Cajas de todas las clases tal como salieron del detector (también las filtradas: un
    # camión sobre la calzada queda "fuera de zona" pero igual tapa la máquina).
    detections = {image_id: list(value.get("boxes", [])) for image_id, value in run["images"].items()}
    traffic = traffic_boxes(c, o, entries)
    for image_id, boxes in traffic["boxes"].items():
        detections.setdefault(image_id, []).extend(boxes)
    filters = parse_config(c.get("detection_filters")) if o["use_zones"] else None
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
        view = view_for(entry, filters["views"]) if filters else None
        context = {"boxes": detections, "zone": view["zone"] if view else None}
        boxes = {}
        for box in targets:
            value = box_state(frames, entry, before, after, box["box"], o, context)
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
             "traffic_sources": traffic["sources"],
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
