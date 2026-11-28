"""Post-detection cleanup: zones of interest per camera view and temporal consistency.

This module never changes the detector or the stored detections. It reads the boxes
already saved for the active run and labels each one:

- ``kept``: passes every configured rule.
- ``outside_zone``: its center falls outside the zone of interest of its view.
- ``static``: an almost identical box sits in the same place on many different days
  (a fixed object, such as a parked trailer or a sign, not activity).
- ``isolated``: the class shows up in this photo but in none of the nearby photos of the
  same view, although there are nearby photos to compare with.
- ``passing_vehicle``: a vagoneta box that the auxiliary «vehículo de paso» layer (COCO
  YOLO11n, ``obra passing-vehicles``) sees as a car or bus, or as any vehicle sitting on the
  road outside the work zone. Only used when that layer exists; ``"passing_vehicles": false``
  turns it off.
- ``backhoe_doubt``: a draga box that the retrained model (layer ``obra backhoe-layer``) sees
  as a retroexcavadora with confidence >= ``min_confidence`` and IoU >= ``iou``. SiteSense has
  no backhoe class, so inside the site its false dragas are mostly backhoes. Only used when that
  layer exists; ``"backhoe_veto": false`` turns it off.

With no ``detection_filters`` key in the config nothing is filtered, so older setups
behave exactly as before.
"""
import fnmatch
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime

STATUSES = ("kept", "outside_zone", "passing_vehicle", "backhoe_doubt", "static", "isolated")
REASONS = {
    "outside_zone": "El centro de la caja queda fuera de la zona de obra de la vista «{view}».",
    "static": "Caja casi idéntica en el mismo lugar durante {days} días distintos: parece un objeto fijo.",
    "isolated": "Solo aparece en esta foto: ninguna de las {neighbors} fotos a ±{hours} h de la misma vista la muestra.",
    "passing_vehicle": "YOLO11n (COCO) ve aquí un {coco} que pasa{where}: vehículo de paso, no maquinaria.",
    "backhoe_doubt": "Dudosa: el modelo reentrenado ve aquí una retroexcavadora (confianza {score}, "
                     "solape {iou}); SiteSense no distingue retroexcavadoras de dragas.",
}
COCO_NAMES = {"car": "carro", "bus": "bus", "truck": "camión", "motorcycle": "moto"}
PASSING_DEFAULTS = {"classes": ["vagoneta"], "iou": .5, "always": ["car", "bus", "motorcycle"]}
# min_confidence 0.5 es provisional: se elige con ``obra backhoe-veto-sweep`` en la prueba congelada.
BACKHOE_DEFAULTS = {"classes": ["draga"], "iou": .5, "min_confidence": .5}
DEFAULT_GROUP = ""


def _number(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError(f"detection_filters: {name} debe ser un número entre {low} y {high}.")
    return value


def _date(value, name):
    if value is None:
        return None
    try:
        return datetime.fromisoformat(str(value)).date().isoformat()
    except ValueError as exc:
        raise ValueError(f"detection_filters: {name} debe ser una fecha AAAA-MM-DD.") from exc


def _classes(value, name):
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ValueError(f"detection_filters: {name} debe ser una lista de clases.")
    return set(value)


def parse_config(raw):
    """Validate the ``detection_filters`` block and normalise it. ``None`` means disabled."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("detection_filters debe ser un objeto.")
    views = []
    for i, view in enumerate(raw.get("views") or []):
        label = f"views[{i}]"
        if not isinstance(view, dict) or not isinstance(view.get("id"), str) or not view["id"].strip():
            raise ValueError(f"detection_filters: {label} necesita un id.")
        rotation = view.get("zone_rotation", 0)
        if rotation not in (0, 180):
            raise ValueError(f"detection_filters: {label}.zone_rotation debe ser 0 o 180.")
        zone = view.get("zone")
        if zone is not None:
            if (not isinstance(zone, list) or len(zone) < 3
                    or not all(isinstance(p, list) and len(p) == 2 for p in zone)):
                raise ValueError(f"detection_filters: {label}.zone debe ser un polígono de al menos 3 puntos [x, y].")
            for p in zone:
                for v in p:
                    _number(v, f"{label}.zone", 0, 1)
            # Stored boxes are in the original photo's coordinates; a zone drawn on the
            # photo turned 180° is converted to those coordinates once, here.
            zone = [[1 - x, 1 - y] for x, y in zone] if rotation == 180 else [[x, y] for x, y in zone]
        start, end = _date(view.get("from_date"), f"{label}.from_date"), _date(view.get("to_date"), f"{label}.to_date")
        if start and end and start > end:
            raise ValueError(f"detection_filters: {label} tiene from_date posterior a to_date.")
        views.append({"id": view["id"].strip(), "from_date": start, "to_date": end,
                      "path_glob": view.get("path_glob"), "zone": zone,
                      "zone_classes": _classes(view.get("zone_classes"), f"{label}.zone_classes"),
                      "description": view.get("description", "")})
    if len({v["id"] for v in views}) != len(views):
        raise ValueError("detection_filters: cada vista necesita un id distinto.")
    isolated = raw.get("isolated")
    if isolated is not None:
        isolated = {"classes": _classes(isolated.get("classes", ["draga"]), "isolated.classes"),
                    "window_hours": _number(isolated.get("window_hours", 3), "isolated.window_hours", 0.1, 72),
                    "min_neighbor_photos": int(_number(isolated.get("min_neighbor_photos", 1),
                                                       "isolated.min_neighbor_photos", 1, 100))}
    static = raw.get("static")
    if static is not None:
        static = {"classes": _classes(static.get("classes"), "static.classes"),
                  "min_days": int(_number(static.get("min_days", 4), "static.min_days", 2, 365)),
                  "iou": _number(static.get("iou", 0.85), "static.iou", 0.5, 1)}
    passing = raw.get("passing_vehicles", {})
    if passing is False:
        passing = None
    elif not isinstance(passing, dict):
        raise ValueError("detection_filters: passing_vehicles debe ser un objeto o false.")
    else:
        passing = {"classes": _classes(passing.get("classes", PASSING_DEFAULTS["classes"]), "passing_vehicles.classes"),
                   "iou": _number(passing.get("iou", PASSING_DEFAULTS["iou"]), "passing_vehicles.iou", .1, 1),
                   "always": _classes(passing.get("always", PASSING_DEFAULTS["always"]), "passing_vehicles.always")}
    backhoe = raw.get("backhoe_veto", {})
    if backhoe is False:
        backhoe = None
    elif not isinstance(backhoe, dict):
        raise ValueError("detection_filters: backhoe_veto debe ser un objeto o false.")
    else:
        backhoe = {"classes": _classes(backhoe.get("classes", BACKHOE_DEFAULTS["classes"]), "backhoe_veto.classes"),
                   "iou": _number(backhoe.get("iou", BACKHOE_DEFAULTS["iou"]), "backhoe_veto.iou", .1, 1),
                   "min_confidence": _number(backhoe.get("min_confidence", BACKHOE_DEFAULTS["min_confidence"]),
                                             "backhoe_veto.min_confidence", .01, .99)}
    return {"views": views, "isolated": isolated, "static": static, "passing": passing, "backhoe": backhoe}


def view_for(entry, views):
    """First view whose dates and path pattern match the photo; ``None`` if none does."""
    date = entry.get("captured_date")
    for view in views:
        if (view["from_date"] or view["to_date"]) and not date:
            continue
        if view["from_date"] and date < view["from_date"]:
            continue
        if view["to_date"] and date > view["to_date"]:
            continue
        if view["path_glob"] and not fnmatch.fnmatch(entry.get("path", ""), view["path_glob"]):
            continue
        return view
    return None


def inside(point, polygon):
    """Ray casting; points on an edge count as inside."""
    x, y = point
    hit = False
    for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1]):
        cross = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)
        if abs(cross) < 1e-12 and min(x1, x2) - 1e-12 <= x <= max(x1, x2) + 1e-12 and min(y1, y2) - 1e-12 <= y <= max(y1, y2) + 1e-12:
            return True
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def _iou(a, b):
    inter = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0


def _center(box):
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def _moment(entry):
    try:
        return datetime.fromisoformat(entry["captured_at"]).timestamp() if entry.get("captured_at") else None
    except ValueError:
        return None


def _number_es(value):
    return f"{value:.2f}".replace(".", ",")


def evaluate(entries, images, raw_config, vehicles=None, backhoes=None):
    """Label every stored box. ``images`` maps image id to ``{"boxes": [...]}``.
    ``vehicles`` (optional) maps image id to the boxes of the «vehículo de paso» layer.
    ``backhoes`` (optional) maps image id to the retroexcavadora boxes of the retrained model.

    Returns ``{"configured", "images": {image_id: {"view_id", "boxes": {box_id: label}}}, "summary", "views"}``.
    """
    config = parse_config(raw_config)
    result = {"configured": config is not None, "images": {}, "views": [], "summary": {}}
    if config is None:
        return result
    by_id = {e["id"]: e for e in entries}
    labels, groups = {}, defaultdict(list)
    for image_id, data in images.items():
        entry = by_id.get(image_id)
        if entry is None:
            continue
        view = view_for(entry, config["views"])
        group = view["id"] if view else DEFAULT_GROUP
        groups[group].append(image_id)
        boxes = {}
        for box in data.get("boxes", []):
            label = {"status": "kept", "reason": None}
            zone = view and view["zone"]
            applies = zone and (view["zone_classes"] is None or box["class"] in view["zone_classes"])
            off_road = applies and not inside(_center(box["box"]), zone)
            if off_road:
                label = {"status": "outside_zone", "reason": REASONS["outside_zone"].format(view=view["id"])}
            passing = config["passing"]
            if passing and vehicles and (passing["classes"] is None or box["class"] in passing["classes"]):
                best = max(((_iou(box["box"], v["box"]), v) for v in vehicles.get(image_id, [])),
                           key=lambda item: item[0], default=(0, None))
                coco = best[1] and best[1].get("coco_class")
                if best[0] >= passing["iou"] and (coco in passing["always"] or off_road):
                    where = " sobre la calzada" if off_road else ""
                    label = {"status": "passing_vehicle", "reason": REASONS["passing_vehicle"].format(
                        coco=COCO_NAMES.get(coco, coco), where=where)}
            backhoe = config["backhoe"]
            if (label["status"] == "kept" and backhoe and backhoes
                    and (backhoe["classes"] is None or box["class"] in backhoe["classes"])):
                best = max(((_iou(box["box"], b["box"]), b) for b in backhoes.get(image_id, [])
                            if b.get("score", 0) >= backhoe["min_confidence"]),
                           key=lambda item: item[0], default=(0, None))
                if best[0] >= backhoe["iou"]:
                    label = {"status": "backhoe_doubt", "reason": REASONS["backhoe_doubt"].format(
                        score=_number_es(best[1]["score"]), iou=_number_es(best[0])),
                        "backhoe": {"score": best[1]["score"], "iou": round(best[0], 3)}}
            boxes[box["id"]] = label
        labels[image_id] = {"view_id": view["id"] if view else None, "boxes": boxes}

    def alive(image_id, box):
        return labels[image_id]["boxes"][box["id"]]["status"] == "kept"

    static = config["static"]
    if static:
        for group, ids in groups.items():
            # Bucket by center so only nearby boxes are compared; IoU >= 0.5 keeps centers close.
            buckets = defaultdict(list)
            items = []
            for image_id in ids:
                date = by_id[image_id].get("captured_date")
                if not date:
                    continue
                for box in images[image_id]["boxes"]:
                    if not alive(image_id, box) or (static["classes"] and box["class"] not in static["classes"]):
                        continue
                    cx, cy = _center(box["box"])
                    key = (box["class"], int(cx * 20), int(cy * 20))
                    item = (image_id, box, date, key)
                    buckets[key].append(item)
                    items.append(item)
            flagged = []
            for image_id, box, date, (cls, gx, gy) in items:
                days = {date}
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        for other_id, other, other_date, _ in buckets.get((cls, gx + dx, gy + dy), ()):
                            if other_date not in days and _iou(box["box"], other["box"]) >= static["iou"]:
                                days.add(other_date)
                if len(days) >= static["min_days"]:
                    flagged.append((image_id, box["id"], len(days)))
            for image_id, box_id, days in flagged:
                labels[image_id]["boxes"][box_id] = {"status": "static",
                                                     "reason": REASONS["static"].format(days=days)}

    isolated = config["isolated"]
    if isolated:
        window = isolated["window_hours"] * 3600
        for group, ids in groups.items():
            timed = sorted((m, i) for i in ids if (m := _moment(by_id[i])) is not None)
            moments = [m for m, _ in timed]
            present = [{box["class"] for box in images[i]["boxes"] if alive(i, box)} for _, i in timed]
            for index, (moment, image_id) in enumerate(timed):
                lo, hi = bisect_left(moments, moment - window), bisect_right(moments, moment + window)
                neighbors = [j for j in range(lo, hi) if j != index]
                if len(neighbors) < isolated["min_neighbor_photos"]:
                    continue
                for box in images[image_id]["boxes"]:
                    cls = box["class"]
                    if not alive(image_id, box) or (isolated["classes"] and cls not in isolated["classes"]):
                        continue
                    if not any(cls in present[j] for j in neighbors):
                        hours = f"{isolated['window_hours']:g}".replace(".", ",")
                        labels[image_id]["boxes"][box["id"]] = {
                            "status": "isolated",
                            "reason": REASONS["isolated"].format(neighbors=len(neighbors), hours=hours)}

    # "passing_vehicle" and "backhoe_doubt" only show up in the summary when their layer is in
    # use, so setups without it keep exactly the same summary as before.
    layers = {"passing_vehicle": bool(config["passing"] and vehicles),
              "backhoe_doubt": bool(config["backhoe"] and backhoes)}
    used = [s for s in STATUSES if layers.get(s, True)]
    summary = defaultdict(lambda: {status: 0 for status in used})
    for image_id, value in labels.items():
        classes = {box["id"]: box["class"] for box in images[image_id]["boxes"]}
        for box_id, label in value["boxes"].items():
            summary[classes[box_id]][label["status"]] += 1
    result["images"] = labels
    result["summary"] = dict(summary)
    result["views"] = [{"id": v["id"], "description": v["description"], "zone": v["zone"],
                        "zone_classes": sorted(v["zone_classes"]) if v["zone_classes"] else None,
                        "from_date": v["from_date"], "to_date": v["to_date"],
                        "photos": len(groups.get(v["id"], []))} for v in config["views"]]
    passing = config["passing"]
    backhoe = config["backhoe"]
    result["rules"] = {
        "backhoe_veto": None if not backhoe else {
            "classes": sorted(backhoe["classes"] or []), "iou": backhoe["iou"],
            "min_confidence": backhoe["min_confidence"], "layer_photos": len(backhoes or {})},
        "passing_vehicles": None if not passing else {
            "classes": sorted(passing["classes"] or []), "iou": passing["iou"], "always": sorted(passing["always"] or []),
            "layer_photos": len(vehicles or {})},
        "isolated": None if not isolated else {**isolated, "classes": sorted(isolated["classes"] or [])},
        "static": None if not static else {**static, "classes": sorted(static["classes"] or [])},
    }
    return result


def kept_boxes(boxes, image_labels):
    """Boxes of one photo that survive the filter (all of them when nothing is configured)."""
    if not image_labels:
        return list(boxes)
    return [b for b in boxes if image_labels["boxes"].get(b["id"], {}).get("status", "kept") == "kept"]


def filter_report(c):
    """Effect of the filter on the active run: what was removed and, where there are complete
    annotations, precision and recall before and after."""
    from .analysis import active_run, inventory, measurements, sample_context

    sample, _ = sample_context(c)
    run = active_run(c, sample)
    if not run:
        raise ValueError("Primero ejecuta detección sobre la muestra actual.")
    from .passing_vehicles import load as load_passing
    entries = inventory(c)["entries"]
    from .backhoe_veto import load as load_backhoes
    vehicles, _ = load_passing(c, entries)
    backhoes, _ = load_backhoes(c, entries)
    labels = evaluate(entries, run["images"], c.get("detection_filters"), vehicles, backhoes)
    if not labels["configured"]:
        raise ValueError("Agrega detection_filters a la configuración para medir el filtro.")
    filtered_run = {**run, "images": {image_id: {**result, "boxes": kept_boxes(result["boxes"], labels["images"].get(image_id))}
                                      for image_id, result in run["images"].items()}}
    before, after = measurements(c, sample, run, []), measurements(c, sample, filtered_run, [])
    paths = {e["id"]: e["path"] for e in sample["entries"]}
    removed = []
    for image_id, value in labels["images"].items():
        boxes = {b["id"]: b for b in run["images"][image_id]["boxes"]}
        for box_id, label in value["boxes"].items():
            if label["status"] != "kept":
                box = boxes[box_id]
                removed.append({"image_id": image_id, "path": paths.get(image_id), "view_id": value["view_id"],
                                "class": box["class"], "score": round(box["score"], 3),
                                "status": label["status"], "reason": label["reason"],
                                **({"backhoe": label["backhoe"]} if "backhoe" in label else {})})
    removed.sort(key=lambda r: (r["path"] or "", r["class"]))

    def rates(m):
        return {name: {k: m["by_class"][name][k] for k in ("reviewed_images", "true_positives", "false_positives",
                                                           "missed_objects", "precision", "recall")}
                for name in m.get("by_class", {})}

    return {"summary": labels["summary"], "views": labels["views"], "rules": labels["rules"],
            "annotated_images": before["reviewed_images"],
            "before": rates(before), "after": rates(after), "removed": removed,
            "note": "Antes y después solo se comparan en fotos con anotación completa. "
                    "Las métricas de detección no incluyen Re-ID."}
