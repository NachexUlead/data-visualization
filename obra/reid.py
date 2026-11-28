"""Visual retrieval for excavators from the current detection run."""

import math

from .analysis import active_run, image_rotation, sample_context
from .sources import open_source
from .storage import digest, now, read_json, write_json

METHOD = "dinov2-small-cls-rgb-v2"


def gallery(c):
    sample, _ = sample_context(c)
    run = active_run(c, sample)
    if not run:
        raise ValueError("Ejecuta la detección de draga antes de preparar el buscador.")
    observations = []
    for entry in sample["entries"]:
        result = run["images"].get(entry["id"], {})
        for box in result.get("boxes", []):
            if box["class"] == "draga":
                observations.append((entry, result["source_sha256"], box))
    return run, observations


def build_index(c, model_path):
    import numpy as np
    import onnxruntime as ort
    from PIL import Image, ImageOps

    if not model_path.is_file() or model_path.suffix != ".onnx":
        raise ValueError("Indica un archivo ONNX local de DINOv2 Small.")
    run, observations = gallery(c)
    if not observations:
        raise ValueError("La corrida activa no contiene dragas.")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])
    mean = np.asarray([.485, .456, .406], dtype=np.float32)
    std = np.asarray([.229, .224, .225], dtype=np.float32)
    vectors = {}
    for entry, expected_sha, box in observations:
        with open_source(c, entry) as (source, sha), Image.open(source) as raw:
            if sha != expected_sha:
                raise ValueError(f"Actualiza la detección de la foto modificada: {entry['path']}")
            image = ImageOps.exif_transpose(raw).convert("RGB")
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
    return {"images": len(vectors), "detections": len(observations), "method": METHOD}


def similar_photos(c, image_id, detection_id):
    run, observations = gallery(c)
    by_detection = {(entry["id"], box["id"]): (entry, sha, box) for entry, sha, box in observations}
    query_key = (image_id, detection_id)
    if query_key not in by_detection:
        return None
    _, query_sha, _ = by_detection[query_key]
    index = read_json(c["out"] / "reid-index.json", {})
    context = (run["sample_id"], run["signature"])
    if (index.get("sample_id"), index.get("signature")) != context or index.get("method") != METHOD:
        raise ValueError("Actualiza el índice visual de las dragas antes de buscar.")
    vectors = index["vectors"]
    query = vectors.get(image_id, {}).get(detection_id)
    if not query:
        raise ValueError("Esta draga todavía no tiene un recorte indexado.")

    review = read_json(c["out"] / "reid-review.json", {})
    known = {}
    if (review.get("sample_id"), review.get("signature")) == context:
        for group in review.get("groups", []):
            status, evidence, unit = group["status"], group["evidence"], group.get("unit_id")
            if status not in {"probable", "confirmed"} or not evidence.strip() or (status == "confirmed" and not unit):
                continue
            members = {(m["image_id"], m["detection_id"]): m["source_sha256"] for m in group["members"]}
            if members.get(query_key) != query_sha:
                continue
            for key, sha in members.items():
                if key in by_detection and by_detection[key][1] == sha:
                    prior = known.get(key)
                    if not prior or status == "confirmed":
                        known[key] = (status, evidence, unit if status == "confirmed" else None)

    matches = []
    for key, (entry, sha, box) in by_detection.items():
        if entry["id"] == image_id or sha == query_sha:
            continue
        vector = vectors.get(entry["id"], {}).get(box["id"])
        if not vector:
            continue
        score = max(-1.0, min(1.0, math.fsum(a * b for a, b in zip(query, vector, strict=True))))
        status, evidence, unit_id = known.get(key, ("similar", None, None))
        matches.append({"image_id": entry["id"], "path": entry["path"], "captured_date": entry.get("captured_date"),
                        "similarity": round(score, 4), "status": status, "evidence": evidence,
                        "unit_id": unit_id, "source_sha256": sha})
    ranks = {"confirmed": 0, "probable": 1, "similar": 2}
    matches.sort(key=lambda m: (ranks[m["status"]], -m["similarity"], m["path"]))
    photos = []
    seen = set()
    for match in matches:
        sha = match.pop("source_sha256")
        if sha not in seen:
            photos.append(match)
            seen.add(sha)
    return {"method": METHOD, "indexed_photos": len(vectors), "matches": photos[:8]}
