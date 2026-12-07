"""Daily machinery activity derived from existing per-photo detections.

The estimate only reads detections already stored for the active run. It does not
identify units: counts are photos with a class and the maximum seen at once.
"""
import csv
import io
from collections import defaultdict
from datetime import datetime

from .work_state import STATES, photo_state

MACHINE_CLASSES = ("draga", "vagoneta")
MAX_GAP_MINUTES = 24 * 60


def _local(value):
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _intervals(observations, cap_seconds):
    """Each positive photo covers half the gap to its neighbours on the same day, capped.

    `observations` is a time-ordered list of (datetime, positive). Overlapping spans are
    merged. A lone positive photo with no neighbours counts for nothing extra: it is a
    sighting, not measured activity.
    """
    spans = []
    for i, (moment, positive) in enumerate(observations):
        if not positive:
            continue
        before = (moment - observations[i - 1][0]).total_seconds() if i else 0
        after = (observations[i + 1][0] - moment).total_seconds() if i + 1 < len(observations) else 0
        start = moment.timestamp() - min(before, cap_seconds) / 2
        end = moment.timestamp() + min(after, cap_seconds) / 2
        if spans and start <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], end)
        else:
            spans.append([start, end])
    return spans


def activity_for(c, min_score=None, gap_minutes=None, include_filtered=False):
    from .api import timeline_for

    gap = c.get("gap_minutes", 120) if gap_minutes is None else gap_minutes
    if not 1 <= gap <= MAX_GAP_MINUTES:
        raise ValueError("gap_minutes debe estar entre 1 y 1440.")
    if min_score is not None and not 0 <= min_score <= 1:
        raise ValueError("min_score debe estar entre 0 y 1.")
    timeline = timeline_for(c)
    detection = timeline["detection"]
    model_classes = []
    if detection:
        parameters = detection["parameters"]
        model_classes = parameters.get("classes") or ([parameters["class"]] if parameters.get("class") else [])
    classes = [name for name in MACHINE_CLASSES if name in model_classes]
    model_confidence = detection["parameters"].get("confidence") if detection else None
    # Boxes under the model threshold were never stored, so a lower request cannot recover them.
    threshold = max((v for v in (min_score, model_confidence) if v is not None), default=None)
    results = detection["images"] if detection else {}
    work, work_note = _work_state(c, detection)
    work_classes = [name for name in classes if work and name in work["parameters"]["classes"]]

    days = defaultdict(lambda: {"photos": 0, "processed": 0, "observations": []})
    undated = 0
    for entry in timeline["inventory"]["entries"]:
        date = entry.get("captured_date")
        if not date:
            undated += 1
            continue
        day = days[date]
        day["photos"] += 1
        result = results.get(entry["id"])
        if result is None:
            continue
        day["processed"] += 1
        counts = {name: 0 for name in classes}
        box_states = {name: [] for name in work_classes}
        saved = (work["images"].get(entry["id"]) or {}).get("boxes", {}) if work else {}
        for box in result["boxes"]:
            if not include_filtered and box.get("filter", {}).get("status", "kept") != "kept":
                continue
            if box["class"] in counts and (threshold is None or box["score"] >= threshold):
                counts[box["class"]] += 1
                if box["class"] in box_states:
                    box_states[box["class"]].append((saved.get(box["id"]) or {}).get("state", "sin_dato"))
        states = {name: photo_state(values) for name, values in box_states.items()}
        day["observations"].append({"id": entry["id"], "at": entry.get("captured_at"), "counts": counts,
                                    "states": states})

    rows = []
    for date in sorted(days):
        day = days[date]
        timed = sorted((o for o in day["observations"] if _local(o["at"])), key=lambda o: o["at"])
        hours = [None] * 24
        for o in timed:
            hour = _local(o["at"]).hour
            slot = hours[hour] or {name: 0 for name in classes}
            for name in classes:
                slot[name] = max(slot[name], o["counts"][name])
            hours[hour] = slot
        hour_states = [None] * 24
        for o in timed:
            hour = _local(o["at"]).hour
            for name, state in o["states"].items():
                if state:
                    slot = hour_states[hour] or {}
                    slot[name] = min(state, slot.get(name, state), key=STATES.index)
                    hour_states[hour] = slot
        by_class = {}
        for name in classes:
            positives = [o for o in day["observations"] if o["counts"][name]]
            spans = _intervals([(_local(o["at"]), o["counts"][name] > 0) for o in timed], gap * 60)
            seen = [o["at"][11:16] for o in timed if o["counts"][name]]
            by_class[name] = {
                "photos": len(positives),
                "detections": sum(o["counts"][name] for o in positives),
                "max_simultaneous": max((o["counts"][name] for o in positives), default=0),
                "first_seen": seen[0] if seen else None,
                "last_seen": seen[-1] if seen else None,
                "approx_hours": round(sum(end - start for start, end in spans) / 3600, 2),
                "first_photo_id": positives[0]["id"] if positives else None,
                "work": _work_hours(timed, name, gap * 60) if name in work_classes else None,
            }
        rows.append({"date": date, "photos": day["photos"], "processed": day["processed"],
                     "timed_photos": len(timed), "hours": hours, "hour_states": hour_states, "by_class": by_class})

    processed_days = [r for r in rows if r["processed"]]
    summary = {
        "days_with_photos": len(rows),
        "days_processed": len(processed_days),
        "undated_photos": undated,
        "unprocessed_photos": sum(r["photos"] - r["processed"] for r in rows),
        "by_class": {name: {
            "days": sum(1 for r in rows if r["by_class"][name]["photos"]),
            "photos": sum(r["by_class"][name]["photos"] for r in rows),
            "approx_hours": round(sum(r["by_class"][name]["approx_hours"] for r in rows), 2),
            "max_simultaneous": max((r["by_class"][name]["max_simultaneous"] for r in rows), default=0),
            "first_day": next((r["date"] for r in rows if r["by_class"][name]["photos"]), None),
            "last_day": next((r["date"] for r in reversed(rows) if r["by_class"][name]["photos"]), None),
            "work": _sum_work([r["by_class"][name]["work"] for r in rows]) if name in work_classes else None,
        } for name in classes},
    }
    return {
        "classes": classes,
        "detection_available": detection is not None,
        "sample_error": timeline["sample_error"],
        "parameters": {
            "min_score": threshold,
            "model_confidence": model_confidence,
            "gap_minutes": gap,
            "weights_name": detection["parameters"].get("weights_name") if detection else None,
            "capture_timezone": timeline["inventory"].get("capture_timezone_assumed"),
            "include_filtered": include_filtered,
        },
        "filters": _filter_summary(detection, classes),
        "work_state": {"available": work is not None, "classes": work_classes, "note": work_note,
                       "generated_at": work.get("generated_at") if work else None,
                       "change_threshold": work["parameters"]["change_threshold"] if work else None},
        "summary": summary,
        "days": rows,
    }


def _work_state(c, detection):
    """Estado trabajando/parada guardado por `obra work-state`, si es de esta corrida."""
    if not detection or not detection.get("signature"):
        return None, None
    from .work_state import load
    return load(c, detection["signature"], detection["sample_id"])


def _work_hours(timed, name, cap_seconds):
    """Reparte las horas de la clase según el estado de cada foto (misma regla de la mitad del hueco)."""
    hours = {state: 0.0 for state in STATES}
    photos = {state: 0 for state in STATES}
    for i, o in enumerate(timed):
        state = o["states"].get(name)
        if not o["counts"][name] or not state:
            continue
        moment = _local(o["at"])
        before = (moment - _local(timed[i - 1]["at"])).total_seconds() if i else 0
        after = (_local(timed[i + 1]["at"]) - moment).total_seconds() if i + 1 < len(timed) else 0
        hours[state] += (min(before, cap_seconds) + min(after, cap_seconds)) / 2 / 3600
        photos[state] += 1
    return {"hours": {k: round(v, 2) for k, v in hours.items()}, "photos": photos}


def _sum_work(values):
    values = [v for v in values if v]
    return {"hours": {s: round(sum(v["hours"][s] for v in values), 2) for s in STATES},
            "photos": {s: sum(v["photos"][s] for v in values) for s in STATES}}


def _filter_summary(detection, classes):
    """How many boxes the post-detection filter removed, per class and reason."""
    filters = (detection or {}).get("filters") or {}
    removed = {name: {k: v for k, v in filters.get("summary", {}).get(name, {}).items() if k != "kept" and v}
               for name in classes}
    return {"configured": bool(filters.get("configured")), "error": filters.get("error"), "removed": removed}


def activity_csv(activity):
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    header = ["fecha", "fotos", "fotos_procesadas"]
    for name in activity["classes"]:
        header += [f"{name}_fotos", f"{name}_max_simultaneas", f"{name}_primera", f"{name}_ultima", f"{name}_horas_aprox"]
    work_classes = (activity.get("work_state") or {}).get("classes") or []
    for name in work_classes:
        header += [f"{name}_horas_trabajando", f"{name}_horas_parada", f"{name}_horas_sin_dato"]
    writer.writerow(header)
    for row in activity["days"]:
        values = [row["date"], row["photos"], row["processed"]]
        for name in activity["classes"]:
            k = row["by_class"][name]
            values += [k["photos"], k["max_simultaneous"], k["first_seen"] or "", k["last_seen"] or "",
                       f"{k['approx_hours']:.2f}".replace(".", ",")]
        for name in work_classes:
            hours = row["by_class"][name]["work"]["hours"]
            values += [f"{hours[state]:.2f}".replace(".", ",") for state in STATES]
        writer.writerow(values)
    return "﻿" + out.getvalue()
