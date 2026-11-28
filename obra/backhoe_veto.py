"""Veto de retroexcavadoras: segunda opinión del modelo reentrenado sobre las dragas de SiteSense.

En proeri, con el filtro de zona, las falsas dragas que quedan son retroexcavadoras dentro de
la obra (SiteSense no tiene esa clase). El modelo reentrenado con 271 fotos reales sí la tiene.
Esta capa corre el reentrenado solo sobre las fotos de la corrida activa y guarda sus cajas de
``retroexcavadora`` en ``backhoe-layer.json``, aparte de la corrida de maquinaria (que no cambia).

Con la capa presente, ``detection_filters`` marca como ``backhoe_doubt`` («dudosa:
retroexcavadora») cada caja de draga que se solapa (IoU ≥ ``iou``) con una retroexcavadora del
reentrenado de confianza ≥ ``min_confidence``. Como los otros estados del filtro, no cuenta en la
línea de tiempo, el resumen, el mapa de calor ni el informe semanal salvo «Incluir lo filtrado».

``min_confidence`` se elige midiendo, no a ojo: ``obra backhoe-veto-sweep`` recorre varios umbrales
sobre fotos con anotación completa (las de la muestra, o un manifiesto como la prueba congelada) y
dice cuántas dragas verdaderas se pierden y cuántas falsas se quitan con cada uno.
"""
from .analysis import active_run, fingerprint, image_rotation, inventory, sample_context
from .sources import open_source
from .storage import annotation_matches, digest, now, read_json, source_key, write_json

LAYER = "retroexcavadora"
FILE = "backhoe-layer.json"
# La capa guarda cajas desde una confianza baja para poder recorrer umbrales sin volver a correr
# el modelo. El umbral que de verdad veta es ``detection_filters.backhoe_veto.min_confidence``.
LAYER_CONFIDENCE = 0.10
DEFAULT_SWEEP = (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)


def detect(c, model_path, confidence=LAYER_CONFIDENCE, imgsz=640, log=None):
    """Comando ``obra backhoe-layer``: corre el modelo reentrenado sobre las fotos de la corrida
    activa, con el mismo giro que usó la detección de maquinaria en cada foto."""
    from PIL import Image, ImageOps

    from .review_queue import _plain, class_map

    if not model_path.is_file() or model_path.suffix != ".pt":
        raise ValueError("Indica un archivo local de pesos .pt existente (el modelo reentrenado); no se descargan pesos.")
    if not 0 < confidence < 1:
        raise ValueError("La confianza debe estar entre 0 y 1.")
    if imgsz < 32 or imgsz % 32:
        raise ValueError("imgsz debe ser un múltiplo positivo de 32.")
    sample, _ = sample_context(c)
    run = active_run(c, sample)
    if not run:
        raise ValueError("Primero ejecuta la detección de maquinaria sobre la muestra actual.")
    mapping = class_map(c)
    from ultralytics import YOLO
    model = YOLO(str(model_path))
    if model.task != "detect":
        raise ValueError("Los pesos deben ser de detección de objetos con cajas rectangulares.")
    ids = [index for index, name in model.names.items() if mapping.get(_plain(name)) == LAYER]
    if not ids:
        raise ValueError("Estos pesos no tienen la clase retroexcavadora. Usa el modelo reentrenado "
                         "(o agrega el nombre en review_queue.class_map).")
    import ultralytics
    params = {"layer": LAYER, "weights_sha256": digest(model_path), "weights_name": model_path.name,
              "labels": sorted(model.names[i] for i in ids), "confidence": confidence, "imgsz": imgsz,
              "device": "cpu", "ultralytics": ultralytics.__version__}
    signature = fingerprint(params)
    entries = {e["id"]: e for e in sample["entries"]}
    images, new, failed = {}, 0, []
    photos = [entries[i] for i in run["images"] if i in entries]
    for n, e in enumerate(photos, 1):
        rotation = image_rotation(run, e["id"])
        cache = c["out"] / "backhoe-layer" / signature / f"{source_key(e)}-r{rotation}.json"
        try:
            with open_source(c, e) as (source, actual_sha):
                result = read_json(cache)
                if result and result.get("source_sha256") != actual_sha:
                    result = None
                if result is None:
                    with Image.open(source) as raw:
                        im = ImageOps.exif_transpose(raw).convert("RGB")
                    prediction = model.predict(im.rotate(180) if rotation else im, classes=ids, conf=confidence,
                                               imgsz=imgsz, device="cpu", verbose=False, save=False)[0]
                    boxes = []
                    for i, b in enumerate(prediction.boxes):
                        box = b.xyxyn[0].tolist()
                        if rotation:
                            box = [1 - box[2], 1 - box[3], 1 - box[0], 1 - box[1]]
                        boxes.append({"id": f"r{i}", "class": LAYER, "label": model.names[int(b.cls.item())],
                                      "score": round(float(b.conf.item()), 4),
                                      "box": [round(min(1, max(0, v)), 5) for v in box]})
                    result = {"source_sha256": actual_sha, "source_key": source_key(e), "processed_at": now(),
                              "rotation": rotation, "boxes": boxes}
                    write_json(cache, result)
                    new += 1
        except (OSError, ValueError) as exc:
            failed.append({"image_id": e["id"], "path": e.get("path"), "error": str(exc)})
            continue
        images[e["id"]] = result
        if log and n % 50 == 0:
            log(f"{n} de {len(photos)} fotos")
    value = {"layer": LAYER, "signature": signature, "parameters": params, "run_signature": run.get("signature"),
             "processed_at": now(), "images": images, "failed": failed}
    write_json(c["out"] / FILE, value)
    return {"signature": signature, "photos": len(images), "new": new, "failed": len(failed),
            "retroexcavadoras": sum(len(r["boxes"]) for r in images.values()), "file": str(c["out"] / FILE)}


def load(c, entries=None):
    """Cajas de retroexcavadora por id de foto, solo donde el SHA-256 sigue coincidiendo con el
    inventario. Devuelve ``({}, None)`` si la capa no existe."""
    data = read_json(c["out"] / FILE)
    if not data:
        return {}, None
    if entries is None:
        entries = inventory(c).get("entries", [])
    sha = {e["id"]: e.get("sha256") for e in entries}
    boxes = {image_id: value.get("boxes", []) for image_id, value in data.get("images", {}).items()
             if image_id in sha and (not sha[image_id] or sha[image_id] == value.get("source_sha256"))}
    params = data.get("parameters") or {}
    return boxes, {"signature": data.get("signature"), "photos": len(boxes), "confidence": params.get("confidence"),
                   "weights_name": params.get("weights_name"), "processed_at": data.get("processed_at")}


# ---------------------------------------------------------------- medir el umbral

def _match(predictions, truth, threshold=0.5):
    """Emparejamiento voraz por IoU (igual que ``analysis.measurements``). Devuelve los índices
    de las predicciones que acertaron."""
    from .analysis import iou

    pairs = sorted(((iou(p, t), i, j) for i, p in enumerate(predictions) for j, t in enumerate(truth)), reverse=True)
    used_p, used_t = set(), set()
    for overlap, i, j in pairs:
        if overlap >= threshold and i not in used_p and j not in used_t:
            used_p.add(i)
            used_t.add(j)
    return used_p


def ground_truth(c, entries, labels=None):
    """Fotos con anotación completa de draga: ``{image_id: {"draga": [...], "retroexcavadora": [...]|None}}``.

    Sin ``labels`` usa las anotaciones de la muestra (``results/annotations``). Con ``labels`` lee
    un manifiesto de ``detection-dataset`` (como la prueba congelada o ``review-queue/manifest.json``)
    y lo cruza con el inventario por ruta o SHA-256."""
    truth = {}
    if labels is None:
        for e in entries:
            gt = read_json(c["out"] / "annotations" / f"{e['id']}.json", {})
            if not gt.get("complete") or not annotation_matches(gt, e):
                continue
            boxes = gt["boxes_by_class"] if "boxes_by_class" in gt else {gt.get("class"): gt["boxes"]}
            if "draga" in boxes:
                truth[e["id"]] = {"draga": boxes["draga"], "retroexcavadora": boxes.get("retroexcavadora")}
        return truth
    value = read_json(labels, None)
    if not isinstance(value, dict) or not isinstance(value.get("images"), list):
        raise ValueError(f"{labels} no es un manifiesto con «images» (formato de detection-dataset).")
    by_key = {}
    for e in entries:
        for key in (e.get("path"), e.get("sha256")):
            if key:
                by_key[str(key).replace("\\", "/")] = e["id"]
    for record in value["images"]:
        if record.get("complete") is False:
            continue
        boxes = record.get("boxes_by_class") or {}
        if "draga" not in boxes:
            continue
        image_id = next((by_key[k] for k in (str(record.get("path") or "").replace("\\", "/"),
                                              record.get("source_sha256")) if k in by_key), None)
        if image_id:
            truth[image_id] = {"draga": boxes["draga"], "retroexcavadora": boxes.get("retroexcavadora")}
    return truth


def _rates(tp, fp, missed):
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + missed) if tp + missed else None
    if precision is None or recall is None:
        f1 = None
    else:
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"true_positives": tp, "false_positives": fp, "missed_objects": missed,
            "precision": None if precision is None else round(precision, 4),
            "recall": None if recall is None else round(recall, 4), "f1": None if f1 is None else round(f1, 4)}


def sweep(c, thresholds=DEFAULT_SWEEP, labels=None, iou=None):
    """Recorre umbrales de ``min_confidence`` y mide la draga en fotos anotadas.

    Cada fila aplica el filtro completo de la configuración (zonas, aislada, objeto fijo...) con
    ese umbral de veto, así el número es el que verá el visor. La fila ``sin veto`` es la base."""
    from .detection_filters import BACKHOE_DEFAULTS, evaluate, kept_boxes

    thresholds = sorted({round(float(t), 4) for t in thresholds})
    if not thresholds or not all(0 < t < 1 for t in thresholds):
        raise ValueError("Los umbrales deben estar entre 0 y 1.")
    sample, _ = sample_context(c)
    run = active_run(c, sample)
    if not run:
        raise ValueError("Primero ejecuta la detección de maquinaria sobre la muestra actual.")
    entries = inventory(c)["entries"]
    layer, info = load(c, entries)
    if not info:
        raise ValueError("Falta la capa de retroexcavadoras: corre antes «obra backhoe-layer --model …».")
    truth = ground_truth(c, entries, labels)
    truth = {i: t for i, t in truth.items() if i in run["images"]}
    if not truth:
        raise ValueError("No hay fotos de la corrida activa con anotación completa de draga para medir.")
    from .passing_vehicles import load as load_passing
    vehicles, _ = load_passing(c, entries)
    raw = c.get("detection_filters") or {}
    if raw.get("backhoe_veto") is False:
        raw = {**raw, "backhoe_veto": {}}
    base = raw.get("backhoe_veto") or {}
    overlap = BACKHOE_DEFAULTS["iou"] if iou is None else iou
    images = {i: {"boxes": run["images"][i]["boxes"]} for i in run["images"]}

    def measure(config):
        labels_ = evaluate(entries, images, config, vehicles, layer)
        tp = fp = missed = 0
        vetoed = {"total": 0, "true_draga": 0, "false_draga": 0, "real_backhoe": 0}
        for image_id, gt in truth.items():
            boxes = images[image_id]["boxes"]
            image_labels = labels_["images"].get(image_id)
            kept = [b for b in kept_boxes(boxes, image_labels) if b["class"] == "draga"]
            hits = _match([b["box"] for b in kept], gt["draga"])
            tp += len(hits)
            fp += len(kept) - len(hits)
            missed += len(gt["draga"]) - len(hits)
            # Qué hizo el veto: cada caja vetada, ¿era una draga de verdad?
            dragas = [b for b in boxes if b["class"] == "draga"]
            true_ids = {dragas[i]["id"] for i in _match([b["box"] for b in dragas], gt["draga"])}
            for b in dragas:
                if image_labels and image_labels["boxes"].get(b["id"], {}).get("status") == "backhoe_doubt":
                    vetoed["total"] += 1
                    vetoed["true_draga" if b["id"] in true_ids else "false_draga"] += 1
                    if gt.get("retroexcavadora") and _match([b["box"]], gt["retroexcavadora"]):
                        vetoed["real_backhoe"] += 1
        return {**_rates(tp, fp, missed), "vetoed": vetoed}

    rows = [{"min_confidence": None, "label": "sin veto", **measure({**raw, "backhoe_veto": False})}]
    for t in thresholds:
        rows.append({"min_confidence": t, "label": f"{t:g}".replace(".", ","),
                     **measure({**raw, "backhoe_veto": {**base, "min_confidence": t, "iou": overlap}})})
    safe = [r for r in rows[1:] if r["vetoed"]["true_draga"] == 0 and r["vetoed"]["total"]]
    best_f1 = max(rows[1:], key=lambda r: (r["f1"] or 0, r["min_confidence"]))
    floor = info.get("confidence")
    return {"photos": len(truth), "labels": str(labels) if labels else "anotaciones de la muestra",
            "iou": overlap, "layer": info, "rows": rows,
            "suggested": {
                # Umbral más bajo (el que más veta) que no se come ninguna draga verdadera.
                "no_true_loss": min(safe, key=lambda r: r["min_confidence"])["min_confidence"] if safe else None,
                "best_f1": best_f1["min_confidence"]},
            "warnings": ([f"Umbrales por debajo de {floor:g}: la capa no guardó cajas tan débiles; "
                          "vuelve a correr backhoe-layer con --confidence más baja."]
                         if floor and thresholds[0] < floor else []),
            "note": "Métricas de detección de draga (IoU ≥ 0,50), separadas de Re-ID. "
                    "El umbral lo decide una persona viendo esta tabla; con pocas dragas el número es frágil."}


def format_sweep(report):
    """Tabla en texto para la consola."""
    def pct(v):
        return "  —  " if v is None else f"{v * 100:5.1f}"

    lines = [f"{report['photos']} fotos anotadas ({report['labels']}), IoU veto ≥ {report['iou']:g}",
             "umbral     P %    R %   F1 %   VP  FP  omit  vetadas (falsas / verdaderas / retro real)"]
    for r in report["rows"]:
        v = r["vetoed"]
        lines.append(f"{r['label']:<9} {pct(r['precision'])}  {pct(r['recall'])}  {pct(r['f1'])}  "
                     f"{r['true_positives']:3d} {r['false_positives']:3d} {r['missed_objects']:5d}  "
                     f"{v['total']} ({v['false_draga']} / {v['true_draga']} / {v['real_backhoe']})")
    s = report["suggested"]
    lines.append(f"Sin perder dragas verdaderas: {s['no_true_loss'] if s['no_true_loss'] is not None else 'ninguno'}; "
                 f"mejor F1: {s['best_f1']}")
    lines.extend(report["warnings"])
    return "\n".join(lines)
