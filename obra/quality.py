"""Filtro de fotos inválidas antes de detectar: oscuras, borrosas o con la cámara movida.

Cada foto recibe medidas simples y reproducibles. Una foto se marca como inválida cuando
alguna medida cruza un umbral de la configuración (``quality_thresholds``). El encuadre se
compara con otras fotos de la misma cámara cercanas en el tiempo, así que un cambio de
encuadre que se mantiene varios días se acepta como la nueva vista y solo se marcan las
fotos aisladas (la cámara apuntando al techo o al cielo, por ejemplo).

Además, cada foto se compara con la **vista de referencia de su tramo de cámara** (ver
``periods.tramo_for``). Así se detecta también una cámara que quedó movida varios días, que la
comparación con vecinas acepta como vista nueva. La referencia es la foto que declara el periodo
(``reference``) o, si no hay, la foto del tramo más parecida a las demás. La comparación usa un
mapa de bordes de 24×18 celdas y busca el mejor desplazamiento de hasta 4 celdas, así que dice si la
escena es otra, si está corrida o si una gran zona lisa (techo, alero, cielo) tapa la obra.
"""

import base64
from collections import defaultdict
from statistics import median

from .periods import period_flags, tramo_for
from .sources import open_source
from .storage import now, read_json, source_key, write_json

DEFAULT_THRESHOLDS = {
    "min_brightness": 40,      # Media de luminancia 0–255: por debajo, noche o lente tapada.
    "max_brightness": 230,     # Por encima, sobreexpuesta o lente saturada.
    "min_contrast": 20,        # Desviación de luminancia: por debajo, imagen lavada, niebla o un plano (techo, lente tapada).
    "min_sharpness": 9.0,      # Desviación de bordes (FIND_EDGES) a 256 px: por debajo, desenfocada.
    "max_view_distance": 30,   # Distancia de Hamming (de 64) a las vecinas de la misma cámara.
    "neighbors": 6,            # Vecinas por lado, ordenadas por hora de captura.
    "min_reference_correlation": 0.25,  # Parecido de bordes con la referencia del tramo (−1 a 1).
    "max_reference_shift_pct": 15,      # Desplazamiento máximo aceptado, en % del ancho o del alto.
    "min_flat_gain": 0.25,              # Fracción extra de celdas lisas que indica techo, alero o cielo.
}

GRID_W, GRID_H, MAX_SHIFT = 24, 18, 4
REFERENCE_CANDIDATES = 25
IMAGE_FLAGS = {"oscura", "sobreexpuesta", "sin_contraste", "borrosa"}
VIEW_KINDS = {"otra_escena": "La escena no se parece a la vista de referencia del tramo",
              "desplazada": "El encuadre está corrido respecto de la referencia",
              "techo_o_alero": "Una gran zona lisa tapa la obra: parece apuntar al techo, al alero o al cielo"}

FLAG_LABELS = {"oscura": "Oscura o de noche", "sobreexpuesta": "Sobreexpuesta", "sin_contraste": "Sin contraste",
               "borrosa": "Borrosa o desenfocada", "encuadre": "Encuadre distinto al de la cámara",
               "noche": "Fuera del horario diurno", "periodo_no_usable": "Periodo de cámara no usable",
               "camara_movida": "Cámara movida respecto de la vista de referencia del tramo"}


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
    from PIL import Image

    inner = filtered.crop((1, 1, max(2, filtered.width - 1), max(2, filtered.height - 1)))
    grid = inner.resize((GRID_W, GRID_H), Image.Resampling.BOX).tobytes()
    return {"brightness": round(stat.mean[0], 2), "contrast": round(stat.stddev[0], 2),
            "sharpness": round(edges.stddev[0], 2), "dhash": f"{bits:016x}",
            "edges": base64.b64encode(grid).decode("ascii")}


def _grid(value):
    data = base64.b64decode(value)
    if len(data) != GRID_W * GRID_H:
        raise ValueError("Mapa de bordes con tamaño inesperado.")
    return list(data)


def _pearson(a, b, dx, dy):
    """Correlación entre a(x, y) y b(x + dx, y + dy) en la zona que se superpone."""
    xs = range(max(0, -dx), min(GRID_W, GRID_W - dx))
    ys = range(max(0, -dy), min(GRID_H, GRID_H - dy))
    pa = [a[y * GRID_W + x] for y in ys for x in xs]
    pb = [b[(y + dy) * GRID_W + x + dx] for y in ys for x in xs]
    n = len(pa)
    ma, mb = sum(pa) / n, sum(pb) / n
    va = sum((p - ma) ** 2 for p in pa)
    vb = sum((q - mb) ** 2 for q in pb)
    if not va or not vb:
        return 0.0  # Un plano (lente tapada, techo liso) no se parece a nada.
    return sum((p - ma) * (q - mb) for p, q in zip(pa, pb)) / (va * vb) ** .5


SHIFTS = sorted(((dx, dy) for dx in range(-MAX_SHIFT, MAX_SHIFT + 1) for dy in range(-MAX_SHIFT, MAX_SHIFT + 1)),
                key=lambda s: (abs(s[0]) + abs(s[1]), s))


def compare_view(reference, photo):
    """(correlación, dx, dy): mejor parecido entre dos mapas de bordes y el corrimiento en celdas.

    dx > 0 quiere decir que la escena aparece corrida hacia la derecha en la foto; dy > 0, hacia abajo.
    """
    a, b = _grid(reference), _grid(photo)
    best = (-2.0, 0, 0)
    for dx, dy in SHIFTS:
        r = _pearson(a, b, dx, dy)
        if r > best[0] + 1e-9:
            best = (r, dx, dy)
    return best


def _flat_share(cells, level):
    return sum(v < level for v in cells) / len(cells)


def view_check(reference, photo, limits):
    """Compara una foto con la referencia de su tramo; devuelve medidas, si se movió y de qué forma."""
    r, dx, dy = compare_view(reference, photo)
    a, b = _grid(reference), _grid(photo)
    level = max(4.0, .25 * sorted(a)[len(a) * 3 // 4])  # Un cuarto del borde típico de la referencia.
    flat_gain = _flat_share(b, level) - _flat_share(a, level)
    shift = {"x_pct": round(100 * dx / GRID_W, 1), "y_pct": round(100 * dy / GRID_H, 1)}
    kind = None
    if r < limits["min_reference_correlation"]:
        kind = "techo_o_alero" if flat_gain >= limits["min_flat_gain"] else "otra_escena"
    elif max(abs(shift["x_pct"]), abs(shift["y_pct"])) > limits["max_reference_shift_pct"]:
        kind = "desplazada"
    return {"correlation": round(r, 3), "shift": shift if kind != "otra_escena" and kind != "techo_o_alero" else None,
            "flat_gain": round(flat_gain, 3), "moved": kind is not None, "kind": kind}


def describe_view(check):
    """Texto corto para una persona: qué pasó con el encuadre."""
    if not check or not check.get("moved"):
        return None
    text = VIEW_KINDS[check["kind"]]
    shift = check.get("shift")
    if check["kind"] == "desplazada" and shift:
        parts = []
        if shift["x_pct"]:
            parts.append(f"{abs(shift['x_pct']):.0f} % hacia la {'derecha' if shift['x_pct'] > 0 else 'izquierda'}")
        if shift["y_pct"]:
            parts.append(f"{abs(shift['y_pct']):.0f} % hacia {'abajo' if shift['y_pct'] > 0 else 'arriba'}")
        text += " (la escena aparece " + " y ".join(parts) + ")"
    return f"{text}; parecido {check['correlation']:.2f}".replace(".", ",")


def choose_references(c, items):
    """Referencia de cada tramo: la declarada en el periodo o la foto más parecida al resto del tramo."""
    by_tramo = defaultdict(list)
    for item in items:
        by_tramo[item["tramo"]].append(item)
    by_path = {item["path"]: item for item in items}
    references, warnings = {}, []
    for tramo, group in sorted(by_tramo.items()):
        group.sort(key=lambda i: (i.get("captured_at") or "", i["id"]))
        declared = group[0].get("_reference")
        if declared:
            chosen = by_path.get(declared)
            if chosen and chosen.get("edges") and not set(chosen.get("_image_flags", [])):
                references[tramo] = {"tramo": tramo, "id": chosen["id"], "path": chosen["path"],
                                     "captured_at": chosen.get("captured_at"), "source": "configurada",
                                     "edges": chosen["edges"]}
                continue
            warnings.append(f"La referencia {declared} del tramo {tramo} no está entre las fotos medidas"
                            " o es oscura, borrosa o sin contraste; se eligió una automática.")
        good = [i for i in group if i.get("edges") and not i["_image_flags"]]
        if len(good) < 3:
            if group:
                warnings.append(f"El tramo {tramo} tiene menos de 3 fotos buenas: no se compara con una referencia.")
            continue
        step = max(1, len(good) // REFERENCE_CANDIDATES)
        candidates = good[::step][:REFERENCE_CANDIDATES]
        grids = [_grid(i["edges"]) for i in candidates]
        scores = []
        for index, grid in enumerate(grids):
            scores.append(median(_pearson(grid, other, 0, 0) for j, other in enumerate(grids) if j != index))
        best = max(range(len(candidates)), key=lambda k: (scores[k], -k))
        chosen = candidates[best]
        references[tramo] = {"tramo": tramo, "id": chosen["id"], "path": chosen["path"],
                             "captured_at": chosen.get("captured_at"), "source": "automática",
                             "candidates": len(candidates), "typical_correlation": round(scores[best], 3),
                             "edges": chosen["edges"]}
    return references, warnings


def suggested_breaks(images, min_photos=6):
    """Rachas largas de cámara movida: probablemente un tramo nuevo que conviene declarar en camera_periods."""
    by_tramo = defaultdict(list)
    for image in images.values():
        if image.get("tramo") and image.get("view_check") is not None:
            by_tramo[image["tramo"]].append(image)
    breaks = []
    for tramo, group in sorted(by_tramo.items()):
        group.sort(key=lambda i: (i.get("captured_at") or "", i["id"]))
        run = []
        for image in group + [None]:
            if image is not None and image["view_check"]["moved"]:
                run.append(image)
                continue
            days = {(i.get("captured_at") or "")[:10] for i in run}
            if len(run) >= min_photos and len(days) >= 2:
                breaks.append({"tramo": tramo, "from": run[0].get("captured_at"), "to": run[-1].get("captured_at"),
                               "photos": len(run), "first_path": run[0]["path"]})
            run = []
    return breaks


def hamming(a, b):
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def flags_for(metrics, view_distance, limits, check=None):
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
    if check and check.get("moved"):
        flags.append("camara_movida")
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


def assess(c, entries, progress=None):
    """Mide y marca las fotos indicadas; reutiliza las medidas guardadas de fotos sin cambios.

    ``progress(hechas, total)`` se llama cada tanto, si se pasa (barra de progreso de la página)."""
    from PIL import Image, ImageOps

    from .analysis import camera_rotations

    limits = thresholds(c)
    rotations = camera_rotations(c, entries)
    previous = read_json(c["out"] / "quality.json", {}).get("images", {})
    items, skipped = [], {}
    for n, e in enumerate(entries, 1):
        if progress and n % 10 == 0:
            progress(n, len(entries))
        key = source_key(e)
        rule_flags, reasons = period_flags(c, e)
        if rule_flags:
            # Periodo no usable o de noche: se descarta por regla, sin abrir la foto.
            skipped[e["id"]] = {"id": e["id"], "path": e["path"], "folder_hint": e.get("folder_hint"),
                                "captured_at": e.get("captured_at"), "source_key": key,
                                "rotation": rotations[e["id"]], "view_distance": None, "tramo": None,
                                "view_check": None, "flags": rule_flags, "reasons": reasons}
            continue
        cached = previous.get(e["id"])
        if cached and cached.get("source_key") == key and cached.get("rotation") == rotations[e["id"]] \
                and cached.get("brightness") is not None and cached.get("edges"):
            metrics = {k: cached[k] for k in ("brightness", "contrast", "sharpness", "dhash", "edges")}
        else:
            with open_source(c, e) as (source, _), Image.open(source) as raw:
                image = ImageOps.exif_transpose(raw).convert("RGB")
            if rotations[e["id"]] == 180:
                image = image.rotate(180)
            metrics = measure(image)
        tramo, period = tramo_for(c, e)
        items.append({"id": e["id"], "path": e["path"], "folder_hint": e.get("folder_hint"),
                      "captured_at": e.get("captured_at"), "source_key": key,
                      "rotation": rotations[e["id"]], "tramo": tramo, **metrics,
                      "_reference": (period or {}).get("reference"),
                      "_image_flags": [f for f in flags_for(metrics, None, limits) if f in IMAGE_FLAGS]})
    distances = view_distances(items, int(limits["neighbors"]))
    references, warnings = choose_references(c, items)
    images = dict(skipped)
    for item in items:
        distance = distances[item["id"]]
        reference = references.get(item["tramo"])
        # Una foto oscura o sin contraste no dice nada del encuadre: solo se compara si la imagen es buena.
        check = view_check(reference["edges"], item["edges"], limits) \
            if reference and not item["_image_flags"] else None
        record = {k: v for k, v in item.items() if not k.startswith("_")}
        flags = flags_for(item, distance, limits, check)
        images[item["id"]] = {**record, "view_distance": distance, "view_check": check, "flags": flags,
                              **({"reasons": [describe_view(check)]} if "camara_movida" in flags else {})}
    report = {"generated_at": now(), "thresholds": limits, "images": images,
              "references": {t: {k: v for k, v in r.items() if k != "edges"} for t, r in references.items()},
              "suggested_breaks": suggested_breaks(images), "warnings": warnings,
              "summary": {"photos": len(images), "invalid": sum(bool(i["flags"]) for i in images.values()),
                          "by_flag": {f: sum(f in i["flags"] for i in images.values()) for f in FLAG_LABELS},
                          "camera_moved_by_kind": {k: sum(1 for i in images.values() if (i.get("view_check") or {}).get("kind") == k)
                                                   for k in VIEW_KINDS},
                          "tramos": len(references)}}
    write_json(c["out"] / "quality.json", report)
    return report


def moved_photos(c, entries):
    """Fotos de ``entries`` con la cámara movida o el encuadre raro, según quality.json vigente.

    Devuelve {id: {"flag", "kind", "detail", "tramo"}}; solo cuenta medidas de la misma versión del archivo.
    """
    report = read_json(c["out"] / "quality.json", {}).get("images", {})
    result = {}
    for e in entries:
        image = report.get(e["id"])
        if not image or image.get("source_key") != source_key(e):
            continue
        flags = image.get("flags") or []
        if "camara_movida" in flags:
            check = image.get("view_check") or {}
            result[e["id"]] = {"flag": "camara_movida", "kind": check.get("kind"), "tramo": image.get("tramo"),
                               "detail": describe_view(check)}
        elif "encuadre" in flags:
            result[e["id"]] = {"flag": "encuadre", "kind": "encuadre", "tramo": image.get("tramo"),
                               "detail": "Encuadre distinto al de las fotos vecinas"}
    return result


def invalid_ids(c, entries):
    """Fotos inválidas: por periodo u horario (sin abrir la foto) o marcadas en quality.json sin cambios."""
    report = read_json(c["out"] / "quality.json", {}).get("images", {})
    return {e["id"] for e in entries
            if period_flags(c, e)[0]
            or (report.get(e["id"], {}).get("flags") and report[e["id"]].get("source_key") == source_key(e))}
