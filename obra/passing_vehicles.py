"""Capa auxiliar «vehículo de paso»: carros, camiones y buses que cruzan delante de la obra.

Es una capa aparte de la maquinaria. Usa los pesos oficiales YOLO11n de COCO (los mismos
``yolo11n.pt`` del registro original) solo con clases de tráfico (``car``, ``truck``,
``bus`` y ``motorcycle`` por omisión). No cambia el detector de maquinaria ni su corrida:
guarda sus cajas en ``passing-vehicles.json`` dentro de la carpeta de resultados, con su
propia firma, y la marca de cada caja es siempre ``vehiculo_paso`` (la clase COCO queda en
``coco_class``).

Quién la usa:

- ``obra work-state`` (patch 0009): tapa estos vehículos antes de comparar fotos seguidas.
  Por eso la capa cubre también las fotos **vecinas** de cada foto de la muestra (misma
  cámara, mismo día, dentro del hueco máximo), no solo la muestra.
- ``detection_filters`` (patch 0004): una vagoneta que YOLO11n ve como carro o bus, o que
  coincide con un vehículo de paso sobre la calzada (fuera de la zona de obra), queda como
  ``passing_vehicle`` y no cuenta en la línea de tiempo, el resumen ni el mapa de calor.
"""
from .analysis import active_run, fingerprint, inventory, sample_context
from .sources import open_source
from .storage import digest, now, read_json, source_key, write_json

LAYER = "vehiculo_paso"
FILE = "passing-vehicles.json"
DEFAULT_CLASSES = ("car", "truck", "bus", "motorcycle")
SCOPES = ("vecinas", "muestra", "todo")
MAX_PHOTOS = 5000


def photos_for(c, scope="vecinas", window=None):
    """Fotos del inventario que necesitan la capa.

    - ``muestra``: las fotos de la muestra activa.
    - ``vecinas``: la muestra más las fotos que ``obra work-state`` compara con cada una.
    - ``todo``: todo el inventario (hasta ``MAX_PHOTOS``)."""
    from .work_state import DEFAULT_GAP_MINUTES, auto_gap_minutes, camera_sequences, options, window_for

    if scope not in SCOPES:
        raise ValueError(f"El alcance debe ser uno de: {', '.join(SCOPES)}.")
    entries = inventory(c).get("entries", [])
    if scope == "todo":
        chosen = [e for e in entries if e.get("sha256") or e.get("source_key")]
    else:
        sample, _ = sample_context(c)
        chosen = list(sample["entries"])
        if scope == "vecinas":
            o = options(c)
            steps = window or o["window"]
            sequences = camera_sequences(entries)
            gaps = auto_gap_minutes(sequences)
            where = {entry["id"]: (key, i) for key, photos in sequences.items() for i, (_, entry) in enumerate(photos)}
            seen = {e["id"] for e in chosen}
            for e in list(chosen):
                if e["id"] not in where:
                    continue
                key, index = where[e["id"]]
                limit = (o["max_gap_minutes"] or gaps.get(key[0], DEFAULT_GAP_MINUTES)) * 60
                before, after = window_for(sequences[key], index, steps, limit)
                for other in before + after:
                    if other["id"] not in seen:
                        seen.add(other["id"])
                        chosen.append(other)
    if len(chosen) > MAX_PHOTOS:
        raise ValueError(f"Son {len(chosen)} fotos; el máximo por corrida es {MAX_PHOTOS}. Usa --scope vecinas.")
    return chosen


def detect(c, model_path, confidence=.25, rotation=None, imgsz=640, classes=None, scope="vecinas", log=None):
    """Comando ``obra passing-vehicles``: corre YOLO11n COCO solo con clases de tráfico."""
    from PIL import Image, ImageOps

    classes = list(classes or DEFAULT_CLASSES)
    if not model_path.is_file() or model_path.suffix != ".pt":
        raise ValueError("Indica un archivo local de pesos .pt existente (yolo11n.pt); no se descargan pesos.")
    if not 0 < confidence < 1:
        raise ValueError("La confianza debe estar entre 0 y 1.")
    if imgsz < 32 or imgsz % 32:
        raise ValueError("imgsz debe ser un múltiplo positivo de 32.")
    if rotation is None:
        # Mismo giro que la detección de maquinaria (proeri: cámara al revés).
        try:
            sample, _ = sample_context(c)
            run = active_run(c, sample)
        except ValueError:
            run = None
        rotation = (run or {}).get("parameters", {}).get("rotation", 0)
    if rotation not in (0, 180):
        raise ValueError("La rotación de inferencia debe ser 0 o 180 grados.")
    photos = photos_for(c, scope)
    from ultralytics import YOLO
    model = YOLO(str(model_path))
    if model.task != "detect":
        raise ValueError("Los pesos deben ser de detección de objetos con cajas rectangulares.")
    ids = {index: name for index, name in model.names.items() if name in classes}
    missing = sorted(set(classes) - set(ids.values()))
    if missing:
        raise ValueError(f"Estos pesos no tienen las clases {missing}. Usa los pesos COCO yolo11n.pt.")
    if any(name in ("draga", "vagoneta") for name in model.names.values()):
        raise ValueError("Estos son pesos de maquinaria; la capa de vehículos de paso usa los pesos COCO yolo11n.pt.")
    import ultralytics
    params = {"layer": LAYER, "weights_sha256": digest(model_path), "weights_name": model_path.name,
              "classes": sorted(classes), "confidence": confidence, "imgsz": imgsz, "rotation": rotation,
              "device": "cpu", "ultralytics": ultralytics.__version__}
    signature = fingerprint(params)
    images, new, failed = {}, 0, []
    for n, e in enumerate(photos, 1):
        cache = c["out"] / "passing-vehicles" / signature / f"{source_key(e)}.json"
        try:
            with open_source(c, e) as (source, actual_sha):
                result = read_json(cache)
                if result and result.get("source_sha256") != actual_sha:
                    result = None
                if result is None:
                    with Image.open(source) as raw:
                        im = ImageOps.exif_transpose(raw).convert("RGB")
                    prediction = model.predict(im.rotate(180) if rotation else im, classes=list(ids), conf=confidence,
                                               imgsz=imgsz, device="cpu", verbose=False, save=False)[0]
                    boxes = []
                    for i, b in enumerate(prediction.boxes):
                        box = b.xyxyn[0].tolist()
                        if rotation:
                            box = [1 - box[2], 1 - box[3], 1 - box[0], 1 - box[1]]
                        boxes.append({"id": f"v{i}", "class": LAYER, "coco_class": ids[int(b.cls.item())],
                                      "score": round(float(b.conf.item()), 4), "box": [round(v, 5) for v in box]})
                    result = {"source_sha256": actual_sha, "source_key": source_key(e), "processed_at": now(),
                              "width": im.width, "height": im.height, "boxes": boxes}
                    write_json(cache, result)
                    new += 1
        except (OSError, ValueError) as exc:
            failed.append({"image_id": e["id"], "path": e.get("path"), "error": str(exc)})
            continue
        images[e["id"]] = result
        if log and n % 50 == 0:
            log(f"{n} de {len(photos)} fotos")
    value = {"layer": LAYER, "signature": signature, "parameters": params, "scope": scope,
             "processed_at": now(), "images": images, "failed": failed}
    write_json(c["out"] / FILE, value)
    counts = {}
    for result in images.values():
        for b in result["boxes"]:
            counts[b["coco_class"]] = counts.get(b["coco_class"], 0) + 1
    return {"signature": signature, "photos": len(images), "new": new, "failed": len(failed),
            "vehicles": counts, "file": str(c["out"] / FILE)}


def load(c, entries=None):
    """Cajas de la capa por id de foto, solo donde el SHA-256 sigue coincidiendo con el
    inventario. Devuelve ``({}, None)`` si la capa no existe."""
    data = read_json(c["out"] / FILE)
    if not data:
        return {}, None
    if entries is None:
        entries = inventory(c).get("entries", [])
    sha = {e["id"]: e.get("sha256") for e in entries}
    boxes = {image_id: value.get("boxes", []) for image_id, value in data.get("images", {}).items()
             if image_id in sha and (not sha[image_id] or sha[image_id] == value.get("source_sha256"))}
    return boxes, {"signature": data.get("signature"), "photos": len(boxes),
                   "parameters": data.get("parameters"), "processed_at": data.get("processed_at")}
