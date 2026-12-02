"""Unidades: qué máquinas hay en la colección y con qué evidencia.

Junta en una sola lista lo que ya existe por separado:

- **Unidades confirmadas** (``reid-review.json``, grupos «confirmed» con identificador y evidencia).
- **Estancias seguidas foto a foto** (``unit-tracks.json``): la misma draga en fotos seguidas de
  una cámara fija. Es evidencia observable de que es la misma máquina en ese rato, pero no dice
  qué unidad es ni la une con otros días.

No inventa identidades: una estancia solo lleva identificador si alguna de sus fotos está en
una unidad confirmada.
"""
from .reid import COLOR_INDEX, COLOR_METHOD, _current, _tracks, gallery
from .storage import read_json


def units(c):
    run, observations = gallery(c)
    by_detection = {(entry["id"], box["id"]): (entry, sha) for entry, sha, box in observations}
    context = (run["sample_id"], run["signature"])

    def member(key):
        entry, _ = by_detection[key]
        return {"image_id": key[0], "detection_id": key[1], "path": entry["path"],
                "captured_at": entry.get("captured_at"), "captured_date": entry.get("captured_date")}

    confirmed, unit_of = [], {}
    review = read_json(c["out"] / "reid-review.json", {})
    if (review.get("sample_id"), review.get("signature")) == context:
        for group in review.get("groups", []):
            if group.get("status") != "confirmed" or not group.get("unit_id") or not str(group.get("evidence", "")).strip():
                continue
            keys = [(m["image_id"], m["detection_id"]) for m in group["members"]
                    if (m["image_id"], m["detection_id"]) in by_detection
                    and by_detection[(m["image_id"], m["detection_id"])][1] == m.get("source_sha256")]
            if not keys:
                continue
            members = sorted((member(k) for k in keys), key=lambda m: (m["captured_at"] or "", m["path"]))
            for k in keys:
                unit_of[k] = group["unit_id"]
            dates = sorted({m["captured_date"] for m in members if m["captured_date"]})
            confirmed.append({"unit_id": group["unit_id"], "evidence": group["evidence"], "photos": len(members),
                              "days": dates, "confirmed_at": group.get("confirmed_at"), "members": members})
    confirmed.sort(key=lambda u: u["unit_id"])

    colors, colors_ok = _current(c, COLOR_INDEX, COLOR_METHOD, context)
    tracks = []
    for track in _tracks(c, run, colors["colors"] if colors_ok else {}):
        keys = [(m["image_id"], m["detection_id"]) for m in track["members"]
                if (m["image_id"], m["detection_id"]) in by_detection
                and by_detection[(m["image_id"], m["detection_id"])][1] == m.get("source_sha256")]
        if len({k[0] for k in keys}) < 2:
            continue
        ids = sorted({unit_of[k] for k in keys if k in unit_of})
        middle = keys[len(keys) // 2]
        tracks.append({"id": track["id"], "camera": track["camera"], "start": track["start"], "end": track["end"],
                       "photos": len({k[0] for k in keys}), "evidence": track["evidence"], "unit_ids": ids,
                       "cover": member(middle), "first": member(keys[0])})
    return {"dragas": len(observations), "confirmed": confirmed, "tracks": tracks,
            "summary": {"units": len(confirmed), "tracks": len(tracks),
                        "tracked_photos": sum(t["photos"] for t in tracks)}}
