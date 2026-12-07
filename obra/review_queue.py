"""Cola de revisión: elegir las fotos que más enseñan al modelo y llevarlas pre-etiquetadas al visor.

El objetivo es pasar de unas 270 fotos etiquetadas a 500–800 sin revisar al azar. ``obra review-queue``:

1. Toma las fotos del inventario que **no** están etiquetadas, ni en el conjunto de prueba congelado,
   ni en otro lote abierto, y salta las fotos malas (``quality.json``, periodos no usables y una
   medida rápida de brillo, contraste y nitidez).
2. Arma un grupo de candidatas repartido por cámara y día, con varias fotos por día para que
   cada foto tenga vecinas con las que compararse.
3. Corre los dos modelos (SiteSense y el reentrenado) sobre las candidatas. Las predicciones se
   guardan en caché por foto y modelo, así que una segunda corrida no repite el trabajo.
4. Puntúa cada foto:
   - **dudosa**: cajas con confianza en la franja 0,3–0,6;
   - **desacuerdo**: un modelo ve algo que el otro no ve, o lo ve con otra clase;
   - **contradice a las vecinas**: el filtro de detecciones (0004) la marca como aislada, fija o
     fuera de zona, o las vecinas de la misma cámara muestran una clase que esta foto no tiene;
   - y un pequeño cupo de fotos vacías, que también hacen falta para entrenar.
5. Elige el lote (unas 100 fotos) con diversidad por grupo de vista y fecha: los grupos de vista
   salen de embeddings DINOv2 de la foto completa, o de la huella dHash si no se da el modelo.

Cada foto del lote lleva las cajas de ambos modelos unidas en una pre-etiqueta. La pantalla
«Revisión rápida» del visor permite aceptar, cambiar la clase, borrar o agregar cajas, y cada
guardado reescribe el manifiesto que lee ``obra detection-dataset``.
"""

import hashlib
import math
import random
import re
import shutil
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from .storage import now, read_json, source_key, write_json

CLASSES = ("draga", "retroexcavadora", "manipulador", "grúa", "vagoneta")
STATUSES = ("accepted", "corrected", "empty", "bad_photo")
REASON_LABELS = {
    "dudosa": "Confianza entre {low} y {high}",
    "desacuerdo": "Los modelos no coinciden",
    "vecinas": "Contradice a las fotos vecinas",
    "vacia": "Foto vacía para equilibrar",
}
# Nombres de clase de los pesos (sin tildes, en minúscula) que se traducen a las clases del proyecto.
DEFAULT_CLASS_MAP = {
    "draga": "draga", "excavator": "draga", "excavadora": "draga",
    "retroexcavadora": "retroexcavadora", "backhoe": "retroexcavadora", "backhoe_loader": "retroexcavadora",
    "manipulador": "manipulador", "manipulador_telescopico": "manipulador", "telehandler": "manipulador",
    "grua": "grúa", "crane": "grúa", "mobile_crane": "grúa", "tower_crane": "grúa", "piloteadora": "grúa",
    "vagoneta": "vagoneta", "dump_truck": "vagoneta", "volquete": "vagoneta",
}
BATCH_ID = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}$")
DEFAULT_PREVIEW_BYTES = 300 * 1024


def _plain(name):
    text = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def class_map(c):
    """Etiqueta del modelo -> clase del proyecto. ``review_queue.class_map`` agrega o corrige nombres."""
    mapping = dict(DEFAULT_CLASS_MAP)
    extra = (c.get("review_queue") or {}).get("class_map") or {}
    if not isinstance(extra, dict) or any(v is not None and v not in CLASSES for v in extra.values()):
        raise ValueError(f"review_queue.class_map debe asociar etiquetas a una de estas clases: {', '.join(CLASSES)} (o null).")
    mapping.update({_plain(k): v for k, v in extra.items()})
    return mapping


def root(c):
    return c["out"] / "review-queue"


# ---------------------------------------------------------------- exclusiones

def read_list(path):
    """Fotos listadas en un archivo: .txt (una ruta, id o SHA-256 por línea) o .json (manifiesto o lista)."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"No existe la lista de fotos: {path}")
    keys = set()
    if path.suffix.lower() == ".json":
        value = read_json(path, {})
        items = value.get("images", []) if isinstance(value, dict) else value
        if not isinstance(items, list):
            raise ValueError(f"{path.name} debe ser una lista o un manifiesto con «images».")
        for item in items:
            if isinstance(item, str):
                keys.add(item.strip())
            elif isinstance(item, dict):
                keys.update(str(item[k]).strip() for k in ("path", "source_sha256", "sha256", "id", "image_id")
                            if item.get(k))
    else:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                keys.add(line)
    keys.discard("")
    return {k.replace("\\", "/") for k in keys}


def listed(entry, keys):
    return bool(keys) and any(v in keys for v in (entry["id"], entry["path"], entry.get("sha256"),
                                                 entry.get("source_key")) if v)


def frozen_files(c, extra=None):
    files = list(extra or [])
    configured = (c.get("review_queue") or {}).get("frozen_test")
    if configured:
        files.extend(configured if isinstance(configured, list) else [configured])
    return [Path(f) if Path(f).is_absolute() else (c["out"].parent / f) for f in files]


def labels_dir(c):
    return root(c) / "labels"


def saved_labels(c):
    folder = labels_dir(c)
    return {p.stem: read_json(p) for p in sorted(folder.glob("*.json"))} if folder.is_dir() else {}


def batches(c):
    folder = root(c) / "batches"
    if not folder.is_dir():
        return []
    return [read_json(p) for p in sorted(folder.glob("*.json"))]


def load_batch(c, batch_id):
    if not BATCH_ID.match(batch_id or ""):
        raise ValueError("Identificador de lote no válido.")
    value = read_json(root(c) / "batches" / f"{batch_id}.json")
    if not value:
        raise ValueError("El lote no existe.")
    return value


# ---------------------------------------------------------------- modelos

def load_predictor(path):
    """Pesos YOLO locales -> función ``predict(imagen, conf, imgsz)`` que devuelve (etiqueta, score, caja)."""
    from ultralytics import YOLO

    model = YOLO(str(path))
    if model.task != "detect":
        raise ValueError(f"{path.name}: los pesos deben ser de detección de objetos.")
    names = dict(model.names)

    def predict(image, confidence, imgsz):
        result = model.predict(image, conf=confidence, imgsz=imgsz, device="cpu", verbose=False, save=False)[0]
        return [(names[int(b.cls.item())], float(b.conf.item()), b.xyxyn[0].tolist()) for b in result.boxes]

    return names, predict


def parse_models(values):
    """``NOMBRE=RUTA`` repetido. Sin nombre se usa el del archivo."""
    models = []
    for value in values or []:
        name, _, path = value.partition("=") if "=" in value else ("", "", value)
        path = Path(path)
        name = (name or path.stem).strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", name):
            raise ValueError(f"Nombre de modelo no válido: {name!r}. Usa letras, números, punto, guion o guion bajo.")
        if not path.is_file() or path.suffix != ".pt":
            raise ValueError(f"No existe el archivo de pesos .pt: {path}")
        models.append((name, path))
    if not models:
        raise ValueError("Indica al menos un modelo con --model NOMBRE=RUTA.pt (lo normal: SiteSense y el reentrenado).")
    if len({n for n, _ in models}) != len(models):
        raise ValueError("Cada --model necesita un nombre distinto.")
    return models


def _iou(a, b):
    inter = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0


def _dedupe(boxes, threshold=0.7):
    """Quita cajas casi idénticas de un mismo modelo (dos etiquetas suyas que caen en la misma clase)."""
    kept = []
    for box in sorted(boxes, key=lambda b: -b["score"]):
        if not any(k["class"] == box["class"] and _iou(k["box"], box["box"]) >= threshold for k in kept):
            kept.append(box)
    return kept


# ---------------------------------------------------------------- vista: DINOv2 o dHash

class Embedder:
    """Embedding DINOv2 Small de la foto completa (mismo preprocesado que el buscador de dragas)."""

    def __init__(self, model_path):
        import numpy as np
        import onnxruntime as ort

        if not model_path.is_file() or model_path.suffix != ".onnx":
            raise ValueError("--dino debe ser el archivo ONNX local de DINOv2 Small.")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.np = np
        self.session = ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])
        self.mean = np.asarray([.485, .456, .406], dtype=np.float32)
        self.std = np.asarray([.229, .224, .225], dtype=np.float32)

    def __call__(self, image):
        from PIL import Image, ImageOps

        np = self.np
        canvas = ImageOps.pad(image, (224, 224), method=Image.Resampling.BICUBIC, color=(124, 116, 104))
        pixels = (np.asarray(canvas, dtype=np.float32) / 255 - self.mean) / self.std
        vector = self.session.run(["last_hidden_state"], {"pixel_values": pixels.transpose(2, 0, 1)[None]})[0][0, 0]
        norm = float(np.linalg.norm(vector))
        return [round(float(v) / norm, 6) for v in vector] if norm else None


def _hamming(a, b):
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def view_groups(items, dino_threshold=0.9, dhash_threshold=12):
    """Agrupa las fotos de cada cámara por encuadre: líder más cercano, con DINOv2 si hay y si no dHash."""
    result = {}
    by_camera = defaultdict(list)
    for item in items:
        by_camera[item["folder_hint"] or ""].append(item)
    for camera, group in sorted(by_camera.items()):
        leaders = []
        for item in sorted(group, key=lambda i: (i["captured_at"] or "", i["id"])):
            vector, dhash = item.get("embedding"), item.get("dhash")
            best = None
            for index, (lv, lh) in enumerate(leaders):
                if vector and lv:
                    close = sum(x * y for x, y in zip(vector, lv)) >= dino_threshold
                elif dhash and lh:
                    close = _hamming(dhash, lh) <= dhash_threshold
                else:
                    close = True
                if close:
                    best = index
                    break
            if best is None:
                leaders.append((vector, dhash))
                best = len(leaders) - 1
            result[item["id"]] = f"{camera or 'sin-camara'}#v{best + 1}"
    return result


# ---------------------------------------------------------------- candidatas

def _day_moment(entry):
    try:
        return datetime.fromisoformat(entry["captured_at"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def candidate_pool(entries, pool, per_day, seed):
    """Reparto por cámara y día: días al azar (reproducible) y fotos espaciadas dentro de cada día."""
    rng = random.Random(seed)
    days = defaultdict(list)
    for e in entries:
        days[(e.get("folder_hint") or "", e.get("captured_date") or "sin-fecha")].append(e)
    by_camera = defaultdict(list)
    for key in sorted(days):
        by_camera[key[0]].append(key)
    for keys in by_camera.values():
        rng.shuffle(keys)
    order = []
    # Turnos entre cámaras para que una cámara con muchas fotos no se quede con todo.
    while any(by_camera.values()):
        for camera in sorted(by_camera):
            if by_camera[camera]:
                order.append(by_camera[camera].pop())
    chosen = []
    for key in order:
        photos = sorted(days[key], key=lambda e: (e.get("captured_at") or "", e["id"]))
        take = min(per_day, len(photos))
        step = len(photos) / take
        chosen.extend(photos[int(i * step + step / 2)] for i in range(take))
        if len(chosen) >= pool:
            break
    return chosen[:pool]


# ---------------------------------------------------------------- disco

def preview_bytes(c):
    folder = c["out"] / "previews"
    sizes = [p.stat().st_size for p in list(folder.glob("*.jpg"))[:200]] if folder.is_dir() else []
    return int(sum(sizes) / len(sizes)) if sizes else DEFAULT_PREVIEW_BYTES


def disk_report(c, photos, reserve_gb):
    folder = c["out"]
    folder.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(folder).free
    # Vista previa de 1600 px que el visor guarda al abrir cada foto, más la predicción y la etiqueta.
    need = photos * (preview_bytes(c) + 12 * 1024)
    return {"photos": photos, "estimated_bytes": need, "free_bytes": free, "reserve_bytes": int(reserve_gb * 1024 ** 3),
            "ok": free - need >= reserve_gb * 1024 ** 3,
            "message": (f"Este lote ocupará unos {need / 1024 ** 2:.{0 if need >= 10 * 1024 ** 2 else 1}f} MB; quedan "
                        f"{free / 1024 ** 3:.1f} GB libres en la carpeta de resultados "
                        f"(reserva mínima {reserve_gb:g} GB).").replace(".", ",").rstrip(",") + "."}


# ---------------------------------------------------------------- predicción con caché

def predict_pool(c, models, entries, confidence, imgsz, dino=None, log=print):
    """Predicciones de cada modelo para cada foto (en caché), más medidas de calidad y huella de vista."""
    from PIL import Image, ImageOps

    from .analysis import camera_rotations
    from .quality import flags_for, measure, thresholds
    from .sources import open_source
    from .storage import digest

    mapping = class_map(c)
    limits = thresholds(c)
    rotations = camera_rotations(c, entries)
    signatures = {name: hashlib.sha256(f"{digest(path)}|{confidence}|{imgsz}".encode()).hexdigest()[:16]
                  for name, path in models}
    loaded = {}
    embed = Embedder(dino) if dino else None
    view_cache_file = root(c) / "views.json"
    view_cache = read_json(view_cache_file, {})
    out = {}
    started = datetime.now()
    for index, e in enumerate(entries, 1):
        key, rotation = source_key(e), rotations[e["id"]]
        cached = {name: read_json(root(c) / "predictions" / signatures[name] / f"{key}-r{rotation}.json")
                  for name, _ in models}
        view = view_cache.get(f"{key}-r{rotation}")
        if view and embed and not view.get("embedding"):
            view = None
        image = None
        if (view is None or not view["flags"]) and (any(v is None for v in cached.values()) or view is None):
            with open_source(c, e) as (source, _), Image.open(source) as raw:
                image = ImageOps.exif_transpose(raw).convert("RGB")
            upright = image.rotate(180) if rotation == 180 else image
        if view is None:
            metrics = measure(upright)
            view = {**metrics, "flags": flags_for(metrics, None, limits)}
            if embed:
                view["embedding"] = embed(upright)
            view_cache[f"{key}-r{rotation}"] = view
        if view["flags"]:
            # Foto mala (oscura, borrosa, sin contraste): no vale la pena correr los modelos.
            out[e["id"]] = {"rotation": rotation, "view": view, "predictions": None}
            continue
        for name, path in models:
            if cached[name] is not None:
                continue
            if name not in loaded:
                loaded[name] = load_predictor(path)
            boxes = []
            for label, score, box in loaded[name][1](upright, confidence, imgsz):
                if rotation == 180:
                    box = [1 - box[2], 1 - box[3], 1 - box[0], 1 - box[1]]
                cls = mapping.get(_plain(label))
                if cls:
                    boxes.append({"class": cls, "label": label, "score": round(score, 4),
                                  "box": [round(min(1, max(0, v)), 5) for v in box]})
            cached[name] = {"source_key": key, "rotation": rotation, "model": name, "weights": path.name,
                            "boxes": _dedupe(boxes)}
            write_json(root(c) / "predictions" / signatures[name] / f"{key}-r{rotation}.json", cached[name])
        out[e["id"]] = {"rotation": rotation, "view": view, "predictions": cached}
        if image is not None and (index % 25 == 0 or index == len(entries)):
            write_json(view_cache_file, view_cache)
            seconds = (datetime.now() - started).total_seconds()
            log(f"  {index}/{len(entries)} fotos procesadas ({seconds / 60:.1f} min)")
    write_json(view_cache_file, view_cache)
    return out, signatures


# ---------------------------------------------------------------- unir y puntuar

def merge_prelabels(predictions, order, minimum):
    """Une las cajas de los modelos: misma caja (IoU ≥ 0,5) en ambos queda una sola; si cambia la clase, se avisa."""
    merged = []
    for name in order:
        for box in predictions[name]["boxes"]:
            if box["score"] < minimum:
                continue
            match = max(((m, _iou(m["box"], box["box"])) for m in merged if name not in m["sources"]),
                        key=lambda v: v[1], default=(None, 0))
            if match[0] is not None and match[1] >= 0.5:
                m = match[0]
                m["sources"][name] = {"class": box["class"], "score": box["score"]}
                if box["score"] > m["score"]:
                    m.update({"class": box["class"], "score": box["score"], "box": box["box"]})
            else:
                merged.append({"class": box["class"], "score": box["score"], "box": box["box"],
                               "sources": {name: {"class": box["class"], "score": box["score"]}}})
    for index, m in enumerate(sorted(merged, key=lambda m: -m["score"])):
        m["id"] = f"p{index}"
        classes = {s["class"] for s in m["sources"].values()}
        m["agreement"] = ("ambos" if len(m["sources"]) == len(order) and len(classes) == 1
                          else "clase distinta" if len(classes) > 1 else "solo " + next(iter(m["sources"])))
    return sorted(merged, key=lambda m: m["id"])


def score_photos(items, order, band, window_hours, filter_config):
    """Puntaje y motivos por foto. ``items`` mapea id -> {entry, predictions, prelabels}."""
    from .detection_filters import evaluate

    low, high = band
    reference = order[0]
    entries = [v["entry"] for v in items.values()]
    per_model = {name: {i: {"boxes": [{**b, "id": str(k)} for k, b in enumerate(v["predictions"][name]["boxes"])
                                      if b["score"] >= low]}
                        for i, v in items.items()} for name in order}
    config = filter_config or {"isolated": {"classes": list(CLASSES), "window_hours": window_hours}}
    labels = {name: evaluate(entries, per_model[name], config)["images"] for name in order}
    # Clases presentes (confianza ≥ low) en cada foto, por cámara y ordenadas en el tiempo.
    present = {i: {b["class"] for name in order for b in per_model[name][i]["boxes"]} for i in items}
    timed = defaultdict(list)
    for i, v in items.items():
        moment = _day_moment(v["entry"])
        if moment is not None:
            timed[v["entry"].get("folder_hint") or ""].append((moment, i))
    neighbors = {}
    for group in timed.values():
        group.sort()
        for moment, i in group:
            neighbors[i] = [j for m, j in group if j != i and abs(m - moment) <= window_hours * 3600]

    for i, v in items.items():
        reasons, details = Counter(), []
        for box in v["prelabels"]:
            if low <= box["score"] <= high:
                reasons["dudosa"] += 1
        for box in v["prelabels"]:
            if box["score"] < low:
                continue
            if box["agreement"] == "clase distinta":
                reasons["desacuerdo"] += 1
                details.append("Un modelo dice " + " y otro ".join(f"{s['class']}" for s in box["sources"].values()))
            elif box["agreement"].startswith("solo ") and len(order) > 1:
                reasons["desacuerdo"] += 1
                details.append(f"Solo {next(iter(box['sources']))} ve {box['class']}")
        for name in order:
            for box_id, label in labels[name].get(i, {}).get("boxes", {}).items():
                if label["status"] != "kept":
                    reasons["vecinas"] += 1
                    if name == reference or len(order) == 1:
                        details.append(label["reason"])
        near = neighbors.get(i, [])
        if len(near) >= 2:
            for cls in sorted(set.intersection(*(present[j] for j in near)) - present[i]):
                reasons["vecinas"] += 1
                details.append(f"Las {len(near)} vecinas muestran {cls} y esta foto no")
        score = (min(reasons["dudosa"], 3) * 1.0 + min(reasons["desacuerdo"], 3) * 1.5
                 + min(reasons["vecinas"], 3) * 1.5)
        v["score"] = round(score, 3)
        v["reasons"] = {k: n for k, n in reasons.items() if n}
        v["details"] = list(dict.fromkeys(details))[:6]
    return items


def pick_batch(items, size, negatives, seed):
    """Elige el lote con rendimiento decreciente por grupo de vista y fecha."""
    rng = random.Random(seed)
    informative = [i for i, v in items.items() if v["score"] > 0]
    empty = [i for i, v in items.items() if v["score"] == 0 and not v["prelabels"]]
    want_empty = min(len(empty), round(size * negatives))
    chosen, used = [], Counter()
    pool = set(informative)
    while pool and len(chosen) < size - want_empty:
        best = max(pool, key=lambda i: (items[i]["score"] / (1 + 0.7 * used[items[i]["group"]]),
                                        -used[items[i]["group"]], i))
        chosen.append(best)
        used[items[best]["group"]] += 1
        pool.discard(best)
    rng.shuffle(empty)
    empty.sort(key=lambda i: used[items[i]["group"]])  # primero, vacías de grupos poco vistos
    for i in empty[:size - len(chosen)]:
        items[i]["reasons"] = {"vacia": 1}
        items[i]["details"] = ["Ningún modelo ve maquinaria: confirma que está vacía"]
        chosen.append(i)
        used[items[i]["group"]] += 1
    return chosen


# ---------------------------------------------------------------- crear un lote

def create_batch(c, model_values, size=100, pool=None, per_day=4, frozen=None, exclude=(), dino=None,
                 confidence=0.15, imgsz=640, band=(0.3, 0.6), negatives=0.1, window_hours=3.0, seed=2026,
                 reserve_gb=2.0, dry_run=False, log=None):
    from .analysis import inventory
    from .quality import invalid_ids

    log = log or (lambda line: print(line, file=sys.stderr))
    if not 10 <= size <= 300:
        raise ValueError("El lote debe tener entre 10 y 300 fotos.")
    if not 0 < band[0] < band[1] < 1:
        raise ValueError("La franja de duda debe cumplir 0 < baja < alta < 1.")
    if not 0 < confidence <= band[0]:
        raise ValueError("--confidence debe ser mayor que 0 y no mayor que la franja baja.")
    if not 0 <= negatives <= 0.5:
        raise ValueError("--negatives debe estar entre 0 y 0,5.")
    if imgsz < 32 or imgsz % 32:
        raise ValueError("imgsz debe ser un múltiplo positivo de 32.")
    if not 1 <= per_day <= 24:
        raise ValueError("--per-day debe estar entre 1 y 24.")
    pool = pool or size * 5
    if pool < size:
        raise ValueError("--pool no puede ser menor que el lote.")
    models = parse_models(model_values)
    entries = inventory(c)["entries"]
    if not entries:
        raise ValueError("Primero genera un inventario con fotografías.")

    frozen_keys = set()
    for f in frozen_files(c, frozen):
        frozen_keys |= read_list(f)
    excluded_keys = set()
    for f in exclude or ():
        excluded_keys |= read_list(f)
    labeled = set(saved_labels(c))
    queued = {item["image_id"] for b in batches(c) for item in b["items"] if item["image_id"] not in labeled}
    invalid = invalid_ids(c, entries)
    skipped = Counter()
    eligible = []
    for e in entries:
        if listed(e, frozen_keys):
            skipped["prueba_congelada"] += 1
        elif e["id"] in labeled or listed(e, excluded_keys):
            skipped["ya_etiquetada"] += 1
        elif e["id"] in queued:
            skipped["en_otro_lote"] += 1
        elif e["id"] in invalid:
            skipped["foto_mala"] += 1
        else:
            eligible.append(e)
    if not frozen_keys:
        log("Aviso: no se indicó el conjunto de prueba congelado (--frozen-test). Ninguna foto queda protegida.")
    if not eligible:
        raise ValueError("No quedan fotos sin etiquetar fuera del conjunto de prueba.")
    candidates = candidate_pool(eligible, pool, per_day, seed)
    disk = disk_report(c, size, reserve_gb)
    log(disk["message"])
    summary = {"inventory": len(entries), "eligible": len(eligible), "candidates": len(candidates),
               "skipped": dict(skipped), "disk": disk, "models": [n for n, _ in models]}
    if not disk["ok"]:
        raise ValueError(disk["message"] + " Libera espacio o baja --size antes de crear el lote.")
    if dry_run:
        return {**summary, "dry_run": True}

    log(f"Corriendo {len(models)} modelo(s) sobre {len(candidates)} candidatas (las ya procesadas salen de la caché)…")
    predicted, signatures = predict_pool(c, models, candidates, confidence, imgsz, dino, log)
    order = [n for n, _ in models]
    items, bad = {}, 0
    for e in candidates:
        value = predicted[e["id"]]
        if value["view"]["flags"]:
            bad += 1
            continue
        items[e["id"]] = {"entry": e, "predictions": value["predictions"], "rotation": value["rotation"],
                          "view": value["view"],
                          "prelabels": merge_prelabels(value["predictions"], order, confidence)}
    summary["skipped"]["foto_mala"] = summary["skipped"].get("foto_mala", 0) + bad
    if not items:
        raise ValueError("Todas las candidatas resultaron fotos malas (oscuras, borrosas o sin contraste).")
    groups = view_groups([{"id": i, "folder_hint": v["entry"].get("folder_hint"),
                           "captured_at": v["entry"].get("captured_at"),
                           "embedding": v["view"].get("embedding"), "dhash": v["view"].get("dhash")}
                          for i, v in items.items()])
    for i, v in items.items():
        v["view_group"] = groups[i]
        v["group"] = f"{groups[i]}|{v['entry'].get('captured_date') or 'sin-fecha'}"
    score_photos(items, order, band, window_hours, c.get("detection_filters"))
    chosen = pick_batch(items, size, negatives, seed)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    batch_id = f"{stamp}-{hashlib.sha256('|'.join(chosen).encode()).hexdigest()[:6]}"
    batch = {
        "id": batch_id, "created_at": now(), "classes": list(CLASSES),
        "models": [{"name": n, "weights": p.name, "signature": signatures[n]} for n, p in models],
        "parameters": {"size": size, "pool": pool, "per_day": per_day, "confidence": confidence, "imgsz": imgsz,
                       "band": list(band), "negatives": negatives, "window_hours": window_hours, "seed": seed,
                       "view_method": "dinov2-small" if dino else "dhash"},
        "frozen_test": {"files": [str(f) for f in frozen_files(c, frozen)], "photos": len(frozen_keys)},
        "summary": {**summary, "view_groups": len(set(groups.values())),
                    "groups": len({items[i]["group"] for i in chosen}),
                    "by_reason": dict(Counter(r for i in chosen for r in items[i]["reasons"]))},
        "items": [{"image_id": i, "path": items[i]["entry"]["path"],
                   "folder_hint": items[i]["entry"].get("folder_hint"),
                   "captured_at": items[i]["entry"].get("captured_at"),
                   "source_key": source_key(items[i]["entry"]), "rotation": items[i]["rotation"],
                   "group": items[i]["group"], "score": items[i]["score"], "reasons": items[i]["reasons"],
                   "details": items[i]["details"], "prelabels": items[i]["prelabels"],
                   "predictions": {n: items[i]["predictions"][n]["boxes"] for n in order}}
                  for i in sorted(chosen, key=lambda i: (-items[i]["score"], i))],
    }
    write_json(root(c) / "batches" / f"{batch_id}.json", batch)
    return {"batch": batch_id, "photos": len(batch["items"]), **batch["summary"],
            "file": str(root(c) / "batches" / f"{batch_id}.json")}


# ---------------------------------------------------------------- etiquetas y manifiesto

def validate_label(value):
    status = value.get("status")
    if status not in STATUSES:
        raise ValueError(f"status debe ser uno de: {', '.join(STATUSES)}.")
    boxes = value.get("boxes")
    if not isinstance(boxes, list) or len(boxes) > 200:
        raise ValueError("boxes debe ser una lista de hasta 200 cajas.")
    clean = []
    for box in boxes:
        coords = box.get("box") if isinstance(box, dict) else None
        if box.get("class") not in CLASSES:
            raise ValueError(f"Clase no válida: {box.get('class')!r}.")
        if (not isinstance(coords, list) or len(coords) != 4
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v <= 1
                           for v in coords)
                or not (coords[0] < coords[2] and coords[1] < coords[3])):
            raise ValueError("Cada caja debe ser [x1,y1,x2,y2], normalizada y con área positiva.")
        origin = str(box.get("origin") or "manual")[:20]
        clean.append({"class": box["class"], "box": [round(v, 5) for v in coords], "origin": origin})
    if status in ("empty", "bad_photo") and clean:
        raise ValueError("Una foto vacía o mala no lleva cajas.")
    if status in ("accepted", "corrected") and not clean:
        raise ValueError("Sin cajas, marca la foto como vacía.")
    return clean


def save_label(c, batch_id, image_id, value):
    from .analysis import inventory
    from .sources import open_source

    batch = load_batch(c, batch_id)
    item = next((i for i in batch["items"] if i["image_id"] == image_id), None)
    if not item:
        raise ValueError("La foto no pertenece a este lote.")
    entry = next((e for e in inventory(c)["entries"] if e["id"] == image_id), None)
    if not entry or source_key(entry) != item["source_key"]:
        raise ValueError("La foto cambió desde que se armó el lote; arma un lote nuevo.")
    reviewer = str(value.get("reviewer") or "").strip()
    if not reviewer or len(reviewer) > 100:
        raise ValueError("Escribe tu nombre para registrar la revisión.")
    boxes = validate_label(value)
    with open_source(c, entry) as (_, sha):
        pass
    prelabels = {p["id"]: p for p in item["prelabels"]}
    kept = [b for b in boxes if b["origin"] in prelabels]
    edits = {"accepted": sum(prelabels[b["origin"]]["class"] == b["class"] and prelabels[b["origin"]]["box"] == b["box"]
                             for b in kept),
             "reclassified": sum(prelabels[b["origin"]]["class"] != b["class"] for b in kept),
             "resized": sum(prelabels[b["origin"]]["class"] == b["class"] and prelabels[b["origin"]]["box"] != b["box"]
                            for b in kept),
             "deleted": len(set(prelabels) - {b["origin"] for b in kept}),
             "added": len(boxes) - len(kept)}
    status = value["status"]
    if status == "accepted" and any(edits[k] for k in ("reclassified", "resized", "deleted", "added")):
        status = "corrected"
    label = {"image_id": image_id, "path": entry["path"], "source_key": source_key(entry), "source_sha256": sha,
             "folder_hint": entry.get("folder_hint"), "captured_date": entry.get("captured_date"),
             "batch": batch_id, "status": status, "boxes": boxes, "edits": edits, "reviewer": reviewer,
             "notes": str(value.get("notes") or "")[:2000], "reviewed_at": now()}
    write_json(labels_dir(c) / f"{image_id}.json", label)
    write_manifest(c)
    return label


def split_for(group, val_fraction):
    bucket = int(hashlib.sha256(group.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return "val" if bucket < val_fraction else "train"


def build_manifest(c, val_fraction=0.15, merge=(), frozen=None):
    """Manifiesto de ``obra detection-dataset`` con las fotos revisadas (sin las malas).

    La partición se decide por cámara y día, así fotos casi iguales no quedan en train y val a la vez.
    El conjunto de prueba congelado nunca entra desde la cola: llega solo con ``merge``.
    """
    if not 0 < val_fraction < 0.5:
        raise ValueError("val_fraction debe estar entre 0 y 0,5.")
    frozen_keys = set()
    for f in frozen_files(c, frozen):
        frozen_keys |= read_list(f)
    images, seen = [], set()
    counts = Counter()
    for image_id, label in sorted(saved_labels(c).items()):
        if label["status"] == "bad_photo":
            counts["bad_photo"] += 1
            continue
        if any(k in frozen_keys for k in (label["path"], label["source_sha256"], image_id, label["source_key"])):
            counts["frozen_test"] += 1
            continue
        group = f"{label.get('folder_hint') or ''}|{label.get('captured_date') or 'sin-fecha'}"
        boxes = {name: [b["box"] for b in label["boxes"] if b["class"] == name] for name in CLASSES}
        images.append({"path": label["path"], "source_sha256": label["source_sha256"], "group": group,
                       "split": split_for(group, val_fraction), "complete": True, "boxes_by_class": boxes,
                       "origin": f"review-queue:{label['batch']}"})
        seen.update((label["path"], label["source_sha256"]))
    for path in merge:
        other = read_json(path, {})
        if (not isinstance(other, dict) or not isinstance(other.get("images"), list)
                or set(other.get("classes") or ("vagoneta", "draga")) - set(CLASSES)):
            raise ValueError(f"{Path(path).name} no es un manifiesto de detection-dataset con estas clases.")
        for record in other["images"]:
            if record.get("path") in seen or record.get("source_sha256") in seen:
                raise ValueError(f"Foto repetida entre la cola y {Path(path).name}: {record.get('path')}")
            boxes = record.get("boxes_by_class") or {}
            images.append({**record, "boxes_by_class": {name: boxes.get(name, []) for name in CLASSES}})
            seen.update((record.get("path"), record.get("source_sha256")))
    by_split = Counter(i["split"] for i in images)
    by_class = {name: sum(len(i["boxes_by_class"][name]) for i in images) for name in CLASSES}
    return {"classes": list(CLASSES), "generated_at": now(), "images": images,
            "summary": {"images": len(images), "by_split": dict(by_split), "boxes": by_class,
                        "empty": sum(not any(i["boxes_by_class"].values()) for i in images), **counts}}


def write_manifest(c):
    manifest = build_manifest(c)
    write_json(root(c) / "manifest.json", manifest)
    return manifest


def progress(c):
    labels = saved_labels(c)
    result = []
    for b in batches(c):
        status = Counter(labels[i["image_id"]]["status"] for i in b["items"] if i["image_id"] in labels)
        result.append({"id": b["id"], "created_at": b["created_at"], "photos": len(b["items"]),
                       "reviewed": sum(status.values()), "by_status": dict(status),
                       "by_reason": b["summary"].get("by_reason", {}), "models": [m["name"] for m in b["models"]]})
    status = Counter(v["status"] for v in labels.values())
    edits = Counter()
    for v in labels.values():
        edits.update(v.get("edits", {}))
    return {"classes": list(CLASSES), "batches": result[::-1],
            "totals": {"reviewed": len(labels), "usable": len(labels) - status["bad_photo"],
                       "by_status": dict(status), "edits": dict(edits)},
            "disk": disk_report(c, 0, 0)}


# ---------------------------------------------------------------- API

def register(app, config):
    from fastapi import HTTPException
    from fastapi.responses import JSONResponse
    from pydantic import BaseModel, Field

    no_store = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

    class Box(BaseModel):
        class_name: str = Field(alias="class")
        box: list[float]
        origin: str | None = None

    class Label(BaseModel):
        status: str
        boxes: list[Box] = Field(default_factory=list, max_length=200)
        reviewer: str = Field(min_length=1, max_length=100)
        notes: str = Field(default="", max_length=2000)

    @app.get("/api/review-queue")
    def queue():
        return JSONResponse(progress(config()), headers=no_store)

    @app.get("/api/review-queue/manifest.json")
    def manifest():
        return JSONResponse(build_manifest(config()), headers={
            **no_store, "Content-Disposition": 'attachment; filename="manifiesto-revision.json"'})

    @app.get("/api/review-queue/{batch_id}")
    def batch(batch_id: str):
        c = config()
        try:
            value = load_batch(c, batch_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        labels = saved_labels(c)
        for item in value["items"]:
            item["label"] = labels.get(item["image_id"])
        return JSONResponse(value, headers=no_store)

    @app.put("/api/review-queue/{batch_id}/items/{image_id}")
    def save(batch_id: str, image_id: str, label: Label):
        data = label.model_dump(by_alias=True)
        return JSONResponse(save_label(config(), batch_id, image_id, data), headers=no_store)
