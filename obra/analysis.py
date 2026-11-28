import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime

from .storage import annotation_matches, digest, now, read_json, source_identity, source_key, write_json
from .sources import open_source


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:24]


def inventory(c):
    value = read_json(c["out"] / "inventory.json", {"status": "pending_source", "entries": [], "summary": None})
    if value.get("source_root") and value["source_root"] != source_identity(c):
        raise ValueError("El inventario corresponde a otra fuente; ejecútalo para la ruta configurada.")
    return value


def prepare_sample(c, limit=12):
    entries = inventory(c)["entries"]
    if not entries:
        raise ValueError("Primero genera un inventario con fotografías.")
    if not 1 <= limit <= 50:
        raise ValueError("La muestra debe tener entre 1 y 50 fotografías.")
    if c.get("exclude_invalid_photos", True):
        from .quality import invalid_ids
        # Las fotos marcadas por `obra quality` (noche, borrosas, cámara movida) no entran a la muestra.
        excluded = invalid_ids(c, entries)
        entries = [e for e in entries if e["id"] not in excluded]
        if not entries:
            raise ValueError("Todas las fotografías quedaron marcadas como inválidas en quality.json.")
    # Reproducible coverage with adjacent pairs for the first association experiment.
    groups = defaultdict(list)
    for e in entries:
        groups[e["folder_hint"]].append(e)
    selected = []
    for index in range(max(map(len, groups.values()))):
        for group in sorted(groups):
            if index < len(groups[group]) and len(selected) < limit:
                selected.append(groups[group][index])
        if len(selected) == min(limit, len(entries)):
            break
    sample_id = fingerprint([(e["id"], source_key(e), e["captured_at"]) for e in selected])
    sample = {"id": sample_id, "created_at": now(), "selection": "round-robin by folder, chronological within folder; first adjacent captures", "entries": selected}
    write_json(c["out"] / "sample.json", sample)
    # Never silently overwrite completed human work.
    review_path = c["out"] / "reviews" / f"{sample_id}.json"
    if not review_path.exists():
        write_json(review_path, {"sample_id": sample_id, "target_class": None, "selection_reason": "",
                                "images": {e["id"]: {"inspected": False, "observations": "", "view_id": None} for e in selected},
                                "views": {}})
    return sample


def sample_context(c):
    sample = read_json(c["out"] / "sample.json")
    if not sample:
        raise ValueError("Primero prepara una muestra.")
    current = {e["id"]: e for e in inventory(c)["entries"]}
    if any(e["id"] not in current or source_key(current[e["id"]]) != source_key(e) or current[e["id"]].get("captured_at") != e["captured_at"] for e in sample["entries"]):
        raise ValueError("La muestra cambió. Genera otra muestra y revisa su contenido.")
    sample["entries"] = [current[e["id"]] for e in sample["entries"]]
    review = read_json(c["out"] / "reviews" / f"{sample['id']}.json", {})
    return sample, review


def target_classes(review):
    classes = review.get("target_classes")
    if classes is None:
        return [review["target_class"]] if review.get("target_class") else []
    if (not isinstance(classes, list) or not classes
            or any(not isinstance(name, str) or not name.strip() for name in classes)
            or len(set(classes)) != len(classes)):
        raise ValueError("target_classes debe contener nombres de clase distintos.")
    return classes


def run_classes(run):
    params = run["parameters"]
    return params["classes"] if "classes" in params else [params["class"]]


def model_class_names(review, names):
    mapping = review.get("model_class_names", {})
    if (not isinstance(mapping, dict) or not set(mapping).issubset(names)
            or any(not isinstance(value, str) or not value.strip() for value in mapping.values())):
        raise ValueError("model_class_names debe asociar clases de la revisión a etiquetas de los pesos.")
    if len({mapping.get(name, name) for name in names}) != len(names):
        raise ValueError("Cada clase de la revisión requiere una etiqueta distinta en los pesos.")
    return {name: value for name, value in mapping.items() if name != value}


def camera_rotations(c, entries, override=None):
    """Rotación de inferencia por foto: la de la línea de comandos o la de cada cámara en la configuración.

    ``camera_rotation`` acepta 0/180 para toda la fuente o un objeto {carpeta: 0|180}; la clave
    ``"*"`` fija el valor por omisión. La carpeta es ``folder_hint`` del inventario.
    """
    if override is not None:
        if override not in (0, 180):
            raise ValueError("La rotación de inferencia debe ser 0 o 180 grados.")
        return {e["id"]: override for e in entries}
    setting = c.get("camera_rotation", 0)
    if isinstance(setting, dict):
        default = setting.get("*", 0)
        values = {e["id"]: setting.get(e.get("folder_hint"), default) for e in entries}
    else:
        values = {e["id"]: setting for e in entries}
    if any(isinstance(v, bool) or v not in (0, 180) for v in [*values.values(), *(setting.values() if isinstance(setting, dict) else [setting])]):
        raise ValueError("camera_rotation debe ser 0, 180 o un objeto {carpeta: 0|180}.")
    from .periods import period_value
    # Un periodo de cámara con rotación (origen y fecha) prevalece sobre la regla por carpeta.
    for e in entries:
        rotation, _ = period_value(c, e, "rotation")
        if rotation is not None:
            values[e["id"]] = rotation
    return values


def image_rotation(run, image_id):
    """Rotación usada al detectar una foto de una corrida guardada."""
    result = run["images"].get(image_id, {})
    if "rotation" in result:
        return result["rotation"]
    value = run["parameters"].get("rotation", 0)
    return value if value in (0, 180) else 0


def detect(c, model_path, confidence=0.25, rotation=None, imgsz=640):
    sample, review = sample_context(c)
    names = target_classes(review)
    if not names or not review.get("selection_reason", "").strip():
        raise ValueError("Elige una clase y justifícala tras la inspección visual en reviews/<muestra>.json.")
    for e in sample["entries"]:
        r = review.get("images", {}).get(e["id"], {})
        if not r.get("inspected") or not r.get("observations", "").strip():
            raise ValueError(f"Falta inspección visual documentada: {e['path']}")
    if not model_path.is_file() or model_path.suffix != ".pt":
        raise ValueError("Indica un archivo local de pesos .pt existente; no se descargan pesos automáticamente.")
    if not 0 < confidence < 1:
        raise ValueError("La confianza debe estar entre 0 y 1.")
    rotations = camera_rotations(c, sample["entries"], rotation)
    distinct = set(rotations.values())
    if imgsz < 32 or imgsz % 32:
        raise ValueError("imgsz debe ser un múltiplo positivo de 32.")
    from ultralytics import YOLO
    model = YOLO(str(model_path))
    if model.task != "detect":
        raise ValueError("Los pesos deben ser de detección de objetos con cajas rectangulares.")
    aliases = model_class_names(review, names)
    requested = {aliases.get(name, name): name for name in names}
    class_ids = {index: requested[name] for index, name in model.names.items() if name in requested}
    if len(class_ids) != len(names) or set(class_ids.values()) != set(names):
        raise ValueError(f"Clases solicitadas: {names}. Disponibles en los pesos: {list(model.names.values())}")
    import ultralytics
    selection = {"class": names[0]} if len(names) == 1 else {"classes": sorted(names)}
    params = {"weights_sha256": digest(model_path), "weights_name": model_path.name, **selection,
              "confidence": confidence, "imgsz": imgsz, "device": "cpu", "ultralytics": ultralytics.__version__, "pipeline": 3}
    mixed = len(distinct) > 1
    if mixed:
        # Cada cámara conserva su orientación; la firma cambia si cambia la asignación.
        params["rotation"] = "por-camara"
        params["rotation_by_camera"] = {e.get("folder_hint"): rotations[e["id"]] for e in sample["entries"]}
    else:
        params["rotation"] = distinct.pop() if distinct else 0
    if aliases:
        params["model_class_names"] = aliases
    signature = fingerprint(params)
    run = {"signature": signature, "sample_id": sample["id"], "parameters": params, "processed_at": now(), "images": {}}
    for e in sample["entries"]:
        rotation = rotations[e["id"]]
        name = f"{source_key(e)}-r{rotation}.json" if mixed else f"{source_key(e)}.json"
        cache = c["out"] / "detections" / signature / name
        with open_source(c, e) as (source, actual_sha):
            result = read_json(cache)
            if result and result.get("source_sha256") != actual_sha:
                raise ValueError("La imagen cambió desde la detección almacenada. Revisa la fuente.")
            if result is None:
                result = predict_photo(model, source, actual_sha, e, rotation, class_ids, confidence, imgsz)
                write_json(cache, result)
        run["images"][e["id"]] = result
    write_json(c["out"] / "run.json", run)
    return run


def predict_photo(model, source, actual_sha, e, rotation, class_ids, confidence, imgsz):
    """Una foto por el detector: cajas en coordenadas de la foto original, aunque se gire la entrada."""
    from PIL import Image, ImageOps
    from .appearance import describe
    with Image.open(source) as raw:
        im = ImageOps.exif_transpose(raw).convert("RGB")
    prediction = model.predict(im.rotate(180) if rotation else im, classes=list(class_ids), conf=confidence, imgsz=imgsz, device="cpu", verbose=False, save=False)[0]
    boxes = []
    for i, b in enumerate(prediction.boxes):
        box = b.xyxyn[0].tolist()
        if rotation:box=[1-box[2],1-box[3],1-box[0],1-box[1]]
        crop = im.crop((int(box[0]*im.width), int(box[1]*im.height), max(int(box[2]*im.width), int(box[0]*im.width)+1), max(int(box[3]*im.height), int(box[1]*im.height)+1))).resize((32,32))
        histogram = crop.histogram()
        feature = [sum(histogram[ch*256+k:ch*256+k+32])/1024 for ch in range(3) for k in range(0,256,32)]
        boxes.append({"id": str(i), "class": class_ids[int(b.cls.item())], "score": float(b.conf.item()), "box": box, "appearance": feature,"appearance_v2":describe(im,box)})
    return {"source_sha256": actual_sha, "source_key": source_key(e), "processed_at": now(), "width": im.width, "height": im.height, "rotation": rotation, "boxes": boxes}


def iou(a, b):
    intersection = max(0, min(a[2],b[2])-max(a[0],b[0])) * max(0, min(a[3],b[3])-max(a[1],b[1]))
    union = (a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1]) - intersection
    return intersection / union if union > 0 else 0


def associate(c, max_minutes=30):
    sample, review = sample_context(c)
    run = active_run(c, sample)
    if not run:
        raise ValueError("Primero ejecuta detección sobre la muestra actual.")
    if not 0 < max_minutes <= 1440:
        raise ValueError("Usa una ventana mayor a cero y de hasta 1440 minutos.")
    groups = defaultdict(list)
    for e in sample["entries"]:
        view = review.get("images", {}).get(e["id"], {}).get("view_id")
        verification = review.get("views", {}).get(view, {})
        if view and verification.get("same_view_verified") and verification.get("time_basis_verified") and verification.get("evidence", "").strip() and e["captured_at"]:
            groups[view].append(e)
    if not groups:
        raise ValueError("Verifica una vista estable y la base temporal con evidencia en el archivo de revisión.")
    links = []
    for view, entries in groups.items():
        entries.sort(key=lambda e: (e["captured_at"], e["id"]))
        for a, b in zip(entries, entries[1:]):
            seconds = (datetime.fromisoformat(b["captured_at"]) - datetime.fromisoformat(a["captured_at"])).total_seconds()
            sha_a = run["images"][a["id"]].get("source_sha256") or a.get("sha256")
            sha_b = run["images"][b["id"]].get("source_sha256") or b.get("sha256")
            if not 0 < seconds <= max_minutes*60 or (sha_a and sha_a == sha_b):
                continue
            candidates = []
            for x in run["images"][a["id"]]["boxes"]:
                for y in run["images"][b["id"]]["boxes"]:
                    if x["class"] != y["class"]:
                        continue
                    color = max(0, 1-sum(abs(u-v) for u,v in zip(x["appearance"],y["appearance"]))/6)
                    overlap = iou(x["box"], y["box"])
                    distance = math.hypot((x["box"][0]+x["box"][2]-y["box"][0]-y["box"][2])/2, (x["box"][1]+x["box"][3]-y["box"][1]-y["box"][3])/2)
                    score = .5*color + .3*overlap + .2*max(0,1-distance)
                    if score >= .5:
                        candidates.append((score, x, y, color, overlap))
            used_a, used_b = set(), set()
            for score, x, y, color, overlap in sorted(candidates, key=lambda v:v[0], reverse=True):
                if x["id"] in used_a or y["id"] in used_b:
                    continue
                used_a.add(x["id"]); used_b.add(y["id"])
                link_id = fingerprint([run["signature"], a["id"], source_key(a), x["id"], b["id"], source_key(b), y["id"]])
                links.append({"id": link_id, "a": a["id"], "b": b["id"], "detection_a": x["id"], "detection_b": y["id"],
                              "view_id": view, "seconds": seconds, "score": score, "color_similarity": color, "iou": overlap,
                              "uncertain": True, "reason": "Hipótesis por color y posición; sin identidad confirmada. Parecido visual y movimiento de cámara pueden confundirla."})
    result = {"sample_id": sample["id"], "signature": run["signature"], "review_signature": fingerprint(review),
              "processed_at": now(), "max_minutes": max_minutes, "method": "greedy one-to-one, same verified view, RGB histogram + IoU + center distance", "links": links}
    write_json(c["out"] / "associations.json", result)
    return result


def active_run(c, sample):
    run = read_json(c["out"] / "run.json")
    if not run or run["sample_id"] != sample["id"]:
        return None
    review = read_json(c["out"] / "reviews" / f"{sample['id']}.json", {})
    names = target_classes(review)
    if sorted(names) != sorted(run_classes(run)) or model_class_names(review, names) != run["parameters"].get("model_class_names", {}):
        return None
    return run


def active_links(c, sample, review, run):
    links = read_json(c["out"] / "associations.json", {})
    if run and links.get("sample_id") == sample["id"] and links.get("signature") == run["signature"] and links.get("review_signature") == fingerprint(review):
        return links.get("links", [])
    return []


def detection_counts():
    return {"reviewed_images": 0, "true_positives": 0, "false_positives": 0, "missed_objects": 0,
            "precision": None, "recall": None, "iou_threshold": 0.5}


def update_rates(counts):
    tp, fp, fn = (counts[key] for key in ("true_positives", "false_positives", "missed_objects"))
    counts["precision"] = tp / (tp + fp) if tp + fp else None
    counts["recall"] = tp / (tp + fn) if tp + fn else None


def measurements(c, sample, run, links):
    result = {**detection_counts(), "associations": {"correct": 0, "incorrect": 0, "uncertain": 0}}
    if run:
        by_class = {name: detection_counts() for name in run_classes(run)}
        for e in sample["entries"]:
            gt = read_json(c["out"] / "annotations" / f"{e['id']}.json", {})
            if not gt.get("complete") or not annotation_matches(gt, e):
                continue
            reviewed = gt["boxes_by_class"] if "boxes_by_class" in gt else {gt.get("class"): gt["boxes"]}
            available = by_class.keys() & reviewed.keys()
            result["reviewed_images"] += bool(available)
            for name in available:
                predictions = [p for p in run["images"][e["id"]]["boxes"] if p["class"] == name]
                boxes = reviewed[name]
                pairs = sorted(((iou(p["box"], box), i, j) for i, p in enumerate(predictions)
                                for j, box in enumerate(boxes)), reverse=True)
                used_p, used_g = set(), set()
                for overlap, i, j in pairs:
                    if overlap >= .5 and i not in used_p and j not in used_g:
                        used_p.add(i)
                        used_g.add(j)
                counts = by_class[name]
                counts["reviewed_images"] += 1
                counts["true_positives"] += len(used_p)
                counts["false_positives"] += len(predictions) - len(used_p)
                counts["missed_objects"] += len(boxes) - len(used_g)
        for counts in by_class.values():
            update_rates(counts)
            for key in ("true_positives", "false_positives", "missed_objects"):
                result[key] += counts[key]
        update_rates(result)
        result["by_class"] = by_class
    for link in links:
        vote = read_json(c["out"] / "link-reviews" / f"{link['id']}.json", {}).get("verdict")
        if vote in result["associations"]:
            result["associations"][vote] += 1
    return result
