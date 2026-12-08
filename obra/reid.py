"""Visual retrieval for excavators from the current detection run."""

import math

from .analysis import active_run, image_rotation, sample_context
from .sources import open_source
from .color_signature import METHOD as COLOR_METHOD
from .color_signature import describe as describe_color
from .color_signature import similarity as color_similarity
from .color_signature import summary as color_summary
from .storage import digest, now, read_json, write_json

METHOD = "dinov2-small-cls-rgb-v2"
COLOR_INDEX = "reid-colors.json"
# Orden «mixto»: el color pesa 0,6 y la forma (DINOv2) 0,4. Ver docs/firma-color-dragas.md.
COLOR_WEIGHT = .6
ORDERS = ("mixto", "color", "forma")
MACHINES = ("draga", "vagoneta")


def gallery(c, classes=("draga",)):
    sample, _ = sample_context(c)
    run = active_run(c, sample)
    if not run:
        raise ValueError("Ejecuta la detección de draga antes de preparar el buscador.")
    observations = []
    for entry in sample["entries"]:
        result = run["images"].get(entry["id"], {})
        for box in result.get("boxes", []):
            if box["class"] in classes:
                observations.append((entry, result["source_sha256"], box))
    return run, observations


def build_index(c, model_path):
    import numpy as np
    import onnxruntime as ort
    from PIL import Image, ImageOps

    if not model_path.is_file() or model_path.suffix != ".onnx":
        raise ValueError("Indica un archivo ONNX local de DINOv2 Small.")
    run, observations = gallery(c, MACHINES)
    if not observations:
        raise ValueError("La corrida activa no contiene dragas.")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])
    mean = np.asarray([.485, .456, .406], dtype=np.float32)
    std = np.asarray([.229, .224, .225], dtype=np.float32)
    vectors, colors = {}, {}
    for entry, expected_sha, box in observations:
        image = _load(c, entry, expected_sha)
        colors.setdefault(entry["id"], {})[box["id"]] = describe_color(image, box["box"], image_rotation(run, entry["id"]))
        x1, y1, x2, y2 = box["box"]
        crop = image.crop((math.floor(x1 * image.width), math.floor(y1 * image.height),
                           math.ceil(x2 * image.width), math.ceil(y2 * image.height)))
        if image_rotation(run, entry["id"]) == 180:
            crop = crop.rotate(180)  # La cámara está invertida: el embedding se calcula con la máquina derecha.
        canvas = ImageOps.pad(crop, (224, 224), method=Image.Resampling.BICUBIC, color=(124, 116, 104))
        pixels = (np.asarray(canvas, dtype=np.float32) / 255 - mean) / std
        tokens = session.run(["last_hidden_state"], {"pixel_values": pixels.transpose(2, 0, 1)[None]})[0]
        vector = tokens[0, 0]
        norm = float(np.linalg.norm(vector))
        if vector.shape != (384,) or not math.isfinite(norm) or norm == 0:
            raise ValueError("El modelo no produjo un embedding DINOv2 válido.")
        vectors.setdefault(entry["id"], {})[box["id"]] = (vector / norm).tolist()
    index = {"method": METHOD, "model_sha256": digest(model_path), "sample_id": run["sample_id"],
             "signature": run["signature"], "generated_at": now(), "vectors": vectors}
    write_json(c["out"] / "reid-index.json", index)
    _write_colors(c, run, colors)
    return {"images": len(vectors), "detections": len(observations), "method": METHOD, "color_method": COLOR_METHOD}


def _load(c, entry, expected_sha):
    from PIL import Image, ImageOps

    with open_source(c, entry) as (source, sha), Image.open(source) as raw:
        if sha != expected_sha:
            raise ValueError(f"Actualiza la detección de la foto modificada: {entry['path']}")
        return ImageOps.exif_transpose(raw).convert("RGB")


def _write_colors(c, run, colors):
    write_json(c["out"] / COLOR_INDEX, {"method": COLOR_METHOD, "sample_id": run["sample_id"],
                                        "signature": run["signature"], "generated_at": now(),
                                        "classes": list(MACHINES), "colors": colors})


def build_color_index(c):
    """Firma de color de cada draga, sin modelo: basta con la corrida de detección."""
    run, observations = gallery(c, MACHINES)
    if not observations:
        raise ValueError("La corrida activa no contiene dragas.")
    colors, skipped, loaded = {}, set(), (None, None)
    for entry, expected_sha, box in observations:
        # Una foto ilegible o cambiada después de la detección no debe dejar a toda la colección sin
        # firma de color (y rehacer el índice en cada búsqueda): se salta y se cuenta.
        if entry["id"] in skipped:
            continue
        if loaded[0] != entry["id"]:
            try:
                loaded = (entry["id"], _load(c, entry, expected_sha))
            except (OSError, ValueError):
                skipped.add(entry["id"])
                continue
        colors.setdefault(entry["id"], {})[box["id"]] = describe_color(loaded[1], box["box"], image_rotation(run, entry["id"]))
    _write_colors(c, run, colors)
    return {"images": len(colors), "detections": len(observations), "method": COLOR_METHOD, "skipped_images": len(skipped)}


def current_colors(c, context, required_class="draga"):
    """Firma de color de la corrida activa (se calcula sola si falta); ``(index, True)`` o ``(None, False)``."""
    colors, ok = _current(c, COLOR_INDEX, COLOR_METHOD, context)
    if ok and required_class in colors.get("classes", ["draga"]):
        return colors, True
    try:
        build_color_index(c)
    except (ImportError, KeyError, OSError, ValueError):  # sin numpy o sin cajas: se busca solo por forma
        return None, False
    return _current(c, COLOR_INDEX, COLOR_METHOD, context)


def _shape_score(cosine):
    """Lleva el coseno DINOv2 (≈0,3 sin relación … 0,95 casi idéntico) a 0–1 para mezclarlo con el color."""
    return max(0.0, min(1.0, (cosine - .3) / .65))


def _tracks(c, run, signatures):
    """Estancias de unit-tracks.json; se calculan solas si faltan o son de otra corrida."""
    from .unit_tracks import compute, load

    value = load(c, run)
    # Estancias calculadas sin firma de color (p. ej. desde «Unidades» antes de buscar) no aplicaron el
    # veto de «colores distintos»: si ahora hay firmas, se rehacen.
    if value is None or (signatures and not value.get("color_signatures")):
        try:
            value = compute(c, signatures)
        except (KeyError, OSError, ValueError):
            return []
    return value.get("tracks", [])


def _current(c, name, method, context):
    index = read_json(c["out"] / name, {})
    if not index:
        return None, False
    return index, (index.get("sample_id"), index.get("signature")) == context and index.get("method") == method


def similar_photos(c, image_id, detection_id, order="mixto"):
    if order not in ORDERS:
        raise ValueError("Orden desconocido: usa mixto, color o forma.")
    run, observations = gallery(c, MACHINES)
    by_detection = {(entry["id"], box["id"]): (entry, sha, box) for entry, sha, box in observations}
    query_key = (image_id, detection_id)
    if query_key not in by_detection:
        return None
    _, query_sha, query_box = by_detection[query_key]
    by_detection = {key: values for key, values in by_detection.items() if values[2]["class"] == query_box["class"]}
    context = (run["sample_id"], run["signature"])
    index, index_ok = _current(c, "reid-index.json", METHOD, context)
    if index and index.get("method") == "dinov2-small-cls-rgb-v1" and (index.get("sample_id"), index.get("signature")) == context:
        index_ok = all(image_rotation(run, image_id) == 0 for image_id in index["vectors"])
    # La firma de color no necesita modelo: se calcula sola la primera vez (segundos por cada 50 fotos).
    colors, colors_ok = current_colors(c, context, query_box["class"])
    # Un índice DINOv2 viejo no se usa a medias: si existe y no corresponde a la corrida, hay que rehacerlo.
    if (index and not index_ok) or not (index or colors_ok):
        raise ValueError("Actualiza el índice visual de las dragas antes de buscar.")
    vectors = index["vectors"] if index else {}
    signatures = colors["colors"] if colors_ok else {}
    query = vectors.get(image_id, {}).get(detection_id)
    query_color = signatures.get(image_id, {}).get(detection_id)
    if not query and not query_color:
        raise ValueError("Esta draga todavía no tiene un recorte indexado.")
    if order == "forma" and not query:
        order = "color"
    if order == "color" and not query_color:
        order = "forma"

    review = read_json(c["out"] / "reid-review.json", {})
    known = {}
    confirmed_units = {}
    if (review.get("sample_id"), review.get("signature")) == context:
        for group in review.get("groups", []):
            status, evidence, unit = group["status"], group["evidence"], group.get("unit_id")
            if status not in {"probable", "confirmed"} or not evidence.strip() or (status == "confirmed" and not unit):
                continue
            members = {(m["image_id"], m["detection_id"]): m["source_sha256"] for m in group["members"]}
            if status == "confirmed":
                for key, sha in members.items():
                    if key in by_detection and by_detection[key][1] == sha:
                        confirmed_units.setdefault(key, set()).add(unit)
            if members.get(query_key) != query_sha:
                continue
            for key, sha in members.items():
                if key in by_detection and by_detection[key][1] == sha:
                    prior = known.get(key)
                    if not prior or status == "confirmed":
                        known[key] = (status, evidence, unit if status == "confirmed" else None)

    # Seguimiento foto a foto (cámara fija): evidencia observable de que es la misma máquina.
    tracks = _tracks(c, run, signatures)
    for track in tracks:
        members = {(m["image_id"], m["detection_id"]): m["source_sha256"] for m in track["members"]}
        if members.get(query_key) != query_sha:
            continue
        for key, sha in members.items():
            if key in by_detection and by_detection[key][1] == sha and known.get(key, ("",))[0] != "confirmed":
                known[key] = ("tracked", track["evidence"], None)

    matches = []
    for key, (entry, sha, box) in by_detection.items():
        if entry["id"] == image_id or sha == query_sha:
            continue
        vector = vectors.get(entry["id"], {}).get(box["id"])
        cosine = None
        if query and vector:
            cosine = max(-1.0, min(1.0, math.fsum(a * b for a, b in zip(query, vector, strict=True))))
        signature = signatures.get(entry["id"], {}).get(box["id"])
        color = color_similarity(query_color, signature)
        if order == "color":
            score = color["score"] if color else None
        elif order == "forma":
            score = cosine
        elif color and cosine is not None:
            score = COLOR_WEIGHT * color["score"] + (1 - COLOR_WEIGHT) * _shape_score(cosine)
        elif color:
            score = color["score"]
        else:
            score = None if cosine is None else _shape_score(cosine)
        if score is None:
            continue
        status, evidence, unit_id = known.get(key, ("similar", None, None))
        subject, candidate = confirmed_units.get(query_key, set()), confirmed_units.get(key, set())
        if len(subject) == len(candidate) == 1 and subject != candidate:
            status, evidence, unit_id = "different", "Las dos detecciones tienen identificadores de unidad distintos.", next(iter(candidate))
        warning = None
        if status != "similar" and color and color["verdict"] == "different":
            warning = "Los colores no coinciden con esta draga: revisa la evidencia del grupo."
        matches.append({"image_id": entry["id"], "detection_id": box["id"], "path": entry["path"], "captured_date": entry.get("captured_date"),
                        "camera": entry.get("camera_id") or entry.get("view_id") or (entry.get("folder_hint") if entry.get("captured_at") else None),
                        "confidence": box.get("score"),
                        "similarity": None if cosine is None else round(cosine, 4), "score": round(score, 4),
                        "color": None if color is None else {"score": color["score"], "verdict": color["verdict"],
                                                             "palette": color_summary(signature)},
                        "status": status, "evidence": evidence, "unit_id": unit_id, "warning": warning,
                        "source_sha256": sha})
    ranks = {"confirmed": 0, "tracked": 1, "probable": 2, "similar": 3, "different": 4}
    matches.sort(key=lambda m: (ranks[m["status"]], -m["score"], m["path"]))
    photos = []
    seen = set()
    for match in matches:
        sha = match.pop("source_sha256")
        if sha not in seen:
            photos.append(match)
            seen.add(sha)
    return {"method": index["method"] if index else None, "color_method": COLOR_METHOD if colors_ok else None, "order": order,
            "indexed_photos": len(vectors or signatures), "query_palette": color_summary(query_color),
            "matches": photos[:8]}
