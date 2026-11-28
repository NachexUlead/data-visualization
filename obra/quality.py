"""Filtro de fotos inválidas antes de detectar: oscuras, borrosas o con la cámara movida.

Cada foto recibe medidas simples y reproducibles. Una foto se marca como inválida cuando
alguna medida cruza un umbral de la configuración (``quality_thresholds``). El encuadre se
compara con otras fotos de la misma cámara cercanas en el tiempo, así que un cambio de
encuadre que se mantiene varios días se acepta como la nueva vista y solo se marcan las
fotos aisladas (la cámara apuntando al techo o al cielo, por ejemplo).
"""

from statistics import median

from .periods import period_flags
from .sources import open_source
from .storage import now, read_json, source_key, write_json

DEFAULT_THRESHOLDS = {
    "min_brightness": 40,      # Media de luminancia 0–255: por debajo, noche o lente tapada.
    "max_brightness": 230,     # Por encima, sobreexpuesta o lente saturada.
    "min_contrast": 20,        # Desviación de luminancia: por debajo, imagen lavada, niebla o un plano (techo, lente tapada).
    "min_sharpness": 9.0,      # Desviación de bordes (FIND_EDGES) a 256 px: por debajo, desenfocada.
    "max_view_distance": 30,   # Distancia de Hamming (de 64) a las vecinas de la misma cámara.
    "neighbors": 6,            # Vecinas por lado, ordenadas por hora de captura.
}

FLAG_LABELS = {"oscura": "Oscura o de noche", "sobreexpuesta": "Sobreexpuesta", "sin_contraste": "Sin contraste",
               "borrosa": "Borrosa o desenfocada", "encuadre": "Encuadre distinto al de la cámara",
               "noche": "Fuera del horario diurno", "periodo_no_usable": "Periodo de cámara no usable"}


def thresholds(c):
    values = {**DEFAULT_THRESHOLDS, **(c.get("quality_thresholds") or {})}
    if any(not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0 for v in values.values()):
        raise ValueError("quality_thresholds debe contener números no negativos.")
    return values


def measure(image):
    """Medidas de una imagen PIL: brillo, contraste, nitidez y huella de encuadre (dHash)."""
    from PIL import ImageFilter, ImageStat

    gray = image.convert("L")
    small = gray.copy()
    small.thumbnail((256, 256))
    stat = ImageStat.Stat(small)
    filtered = small.filter(ImageFilter.FIND_EDGES)
    # El filtro marca el borde del cuadro como arista; se descarta un píxel por lado.
    edges = ImageStat.Stat(filtered.crop((1, 1, max(2, filtered.width - 1), max(2, filtered.height - 1))))
    tiny = gray.resize((9, 8))
    pixels = list(tiny.getdata()) if not hasattr(tiny, "get_flattened_data") else list(tiny.get_flattened_data())
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (pixels[row * 9 + col] > pixels[row * 9 + col + 1])
    return {"brightness": round(stat.mean[0], 2), "contrast": round(stat.stddev[0], 2),
            "sharpness": round(edges.stddev[0], 2), "dhash": f"{bits:016x}"}


def hamming(a, b):
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def flags_for(metrics, view_distance, limits):
    flags = []
    if metrics["brightness"] < limits["min_brightness"]:
        flags.append("oscura")
    if metrics["brightness"] > limits["max_brightness"]:
        flags.append("sobreexpuesta")
    if metrics["contrast"] < limits["min_contrast"]:
        flags.append("sin_contraste")
    if metrics["sharpness"] < limits["min_sharpness"]:
        flags.append("borrosa")
    if view_distance is not None and view_distance > limits["max_view_distance"]:
        flags.append("encuadre")
    return flags


def view_distances(items, neighbors):
    """Mediana de la distancia de cada foto a sus vecinas de la misma cámara (None si no hay vecinas)."""
    result = {}
    by_camera = {}
    for item in items:
        by_camera.setdefault(item["folder_hint"], []).append(item)
    for group in by_camera.values():
        group.sort(key=lambda i: (i.get("captured_at") or "", i["id"]))
        for index, item in enumerate(group):
            near = group[max(0, index - neighbors):index] + group[index + 1:index + 1 + neighbors]
            result[item["id"]] = median(hamming(item["dhash"], n["dhash"]) for n in near) if near else None
    return result


def assess(c, entries):
    """Mide y marca las fotos indicadas; reutiliza las medidas guardadas de fotos sin cambios."""
    from PIL import Image, ImageOps

    from .analysis import camera_rotations

    limits = thresholds(c)
    rotations = camera_rotations(c, entries)
    previous = read_json(c["out"] / "quality.json", {}).get("images", {})
    items, skipped = [], {}
    for e in entries:
        key = source_key(e)
        rule_flags, reasons = period_flags(c, e)
        if rule_flags:
            # Periodo no usable o de noche: se descarta por regla, sin abrir la foto.
            skipped[e["id"]] = {"id": e["id"], "path": e["path"], "folder_hint": e.get("folder_hint"),
                                "captured_at": e.get("captured_at"), "source_key": key,
                                "rotation": rotations[e["id"]], "view_distance": None,
                                "flags": rule_flags, "reasons": reasons}
            continue
        cached = previous.get(e["id"])
        if cached and cached.get("source_key") == key and cached.get("rotation") == rotations[e["id"]] \
                and cached.get("brightness") is not None:
            metrics = {k: cached[k] for k in ("brightness", "contrast", "sharpness", "dhash")}
        else:
            with open_source(c, e) as (source, _), Image.open(source) as raw:
                image = ImageOps.exif_transpose(raw).convert("RGB")
            if rotations[e["id"]] == 180:
                image = image.rotate(180)
            metrics = measure(image)
        items.append({"id": e["id"], "path": e["path"], "folder_hint": e.get("folder_hint"),
                      "captured_at": e.get("captured_at"), "source_key": key,
                      "rotation": rotations[e["id"]], **metrics})
    distances = view_distances(items, int(limits["neighbors"]))
    images = dict(skipped)
    for item in items:
        distance = distances[item["id"]]
        images[item["id"]] = {**item, "view_distance": distance, "flags": flags_for(item, distance, limits)}
    report = {"generated_at": now(), "thresholds": limits, "images": images,
              "summary": {"photos": len(images), "invalid": sum(bool(i["flags"]) for i in images.values()),
                          "by_flag": {f: sum(f in i["flags"] for i in images.values()) for f in FLAG_LABELS}}}
    write_json(c["out"] / "quality.json", report)
    return report


def invalid_ids(c, entries):
    """Fotos inválidas: por periodo u horario (sin abrir la foto) o marcadas en quality.json sin cambios."""
    report = read_json(c["out"] / "quality.json", {}).get("images", {})
    return {e["id"] for e in entries
            if period_flags(c, e)[0]
            or (report.get(e["id"], {}).get("flags") and report[e["id"]].get("source_key") == source_key(e))}
