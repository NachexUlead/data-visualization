"""Seguimiento foto a foto: la misma draga en fotos seguidas de una cámara fija.

En una cámara fija que toma una foto cada pocos minutos, una draga que aparece en dos fotos
seguidas casi en el mismo lugar es la misma máquina: no hay tiempo para que se vaya y llegue
otra igual al mismo sitio. Encadenando esos pasos se arma su **estancia** (de qué hora a qué
hora estuvo, en cuántas fotos). Es evidencia observable, no un parecido: por eso el buscador
la muestra como «Misma unidad · seguida foto a foto», por encima de «probable».

Reglas (todas visibles en ``unit-tracks.json``):

- Solo fotos de la misma cámara (carpeta) y del mismo día, en orden, separadas a lo sumo por
  ``max_gap_minutes`` (por omisión, 2,5 veces el ritmo de la cámara, entre 10 y 60 min).
- Un paso une dos dragas si sus cajas se solapan (IoU ≥ ``min_iou``) o si el centro se movió
  poco (≤ ``max_shift`` del tamaño de la caja) con tamaño parecido. La draga gira y mueve la
  pluma, así que la caja cambia; por eso el umbral es bajo pero exige continuidad.
- Si se puede, el paso tampoco puede tener «colores distintos» (firma de color).
- Si dos dragas pueden ser la continuación de una misma caja (se cruzan o están juntas), el
  paso es **ambiguo** y no se une: se corta la estancia antes que mezclar dos máquinas.
- Se tolera una foto sin detección en medio (``skip``), siempre dentro del hueco máximo.
- **Reaparición**: el detector a veces no ve la máquina en 2–5 fotos seguidas (un camión que tapa,
  una foto movida). Si la estancia termina y otra empieza poco después (≤ ``reappear_minutes``)
  con la caja prácticamente en el mismo sitio (IoU ≥ ``reappear_iou``), sin colores distintos y
  sin otra draga ocupando ese sitio mientras tanto, se unen. Debe ser la única opción de cada lado
  y al menos un lado tiene que ser ya una estancia (dos detecciones sueltas no bastan).
- **Cajas duplicadas**: si el detector pone dos cajas sobre la misma máquina (una dentro de la
  otra, ``duplicate_containment``), la más chica se une a la estancia de la grande en vez de
  volver ambiguo el paso.

Lo que NO hace: unir días distintos. Una máquina que pasa la noche en el mismo sitio
probablemente es la misma, pero eso queda como «probable» para el buscador de color y forma.
"""
from collections import defaultdict

from .analysis import active_run, inventory, sample_context
from .storage import now, read_json, write_json
from .analysis import iou as _iou
from .sequences import auto_gap_minutes, camera_sequences

METHOD = "unit-tracks-v2"
DEFAULTS = {"min_iou": .3, "max_shift": .5, "size_ratio": 1.8, "max_gap_minutes": None, "skip": 1,
            "ambiguity": .6, "classes": ["draga"], "reappear_minutes": 30, "reappear_iou": .6,
            "duplicate_containment": .9}
DEFAULT_GAP_MINUTES = 30
# Seguir «foto a foto» solo tiene sentido con fotos frecuentes. Con una cámara que toma una foto
# cada 2 h, dos cajas en el mismo sitio pueden ser otra máquina o un objeto fijo confundido
# (medido en proeri, 5 fotos al día: dos detecciones falsas quedaban «seguidas»). Tope: 60 min.
MAX_AUTO_GAP_MINUTES = 60


def options(c):
    raw = c.get("unit_tracks") or {}
    if not isinstance(raw, dict):
        raise ValueError("unit_tracks debe ser un objeto.")
    o = {**DEFAULTS, **raw}
    limits = {"min_iou": (0, 1), "max_shift": (0, 3), "size_ratio": (1, 5), "ambiguity": (0, 1),
              "reappear_minutes": (0, 240), "reappear_iou": (0, 1), "duplicate_containment": (.5, 1)}
    for name, (low, high) in limits.items():
        value = o[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"unit_tracks: {name} debe ser un número entre {low} y {high}.")
    if o["max_gap_minutes"] is not None and not (isinstance(o["max_gap_minutes"], (int, float)) and 1 <= o["max_gap_minutes"] <= 720):
        raise ValueError("unit_tracks: max_gap_minutes debe estar entre 1 y 720.")
    if not isinstance(o["skip"], int) or isinstance(o["skip"], bool) or not 0 <= o["skip"] <= 3:
        raise ValueError("unit_tracks: skip debe ser 0, 1, 2 o 3.")
    return o


def _center_shift(a, b):
    """Cuánto se movió el centro, relativo al tamaño de la caja (diagonal media)."""
    ca = ((a[0] + a[2]) / 2, (a[1] + a[3]) / 2)
    cb = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    diag = (((a[2] - a[0]) ** 2 + (a[3] - a[1]) ** 2) ** .5 + ((b[2] - b[0]) ** 2 + (b[3] - b[1]) ** 2) ** .5) / 2
    return ((ca[0] - cb[0]) ** 2 + (ca[1] - cb[1]) ** 2) ** .5 / diag if diag > 0 else 9.0


def _area(box):
    return max(1e-9, (box[2] - box[0]) * (box[3] - box[1]))


def _containment(a, b):
    """Parte de la caja más chica que queda dentro de la otra."""
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return w * h / min(_area(a), _area(b))


def split_duplicates(boxes, scores, limit):
    """(principales, duplicadas→principal): una caja casi entera dentro de otra es la misma máquina."""
    order = sorted(boxes, key=lambda k: (-_area(boxes[k]), -scores.get(k, 0), k))
    main, duplicates = {}, {}
    for key in order:
        owner = next((m for m in main if _containment(main[m], boxes[key]) >= limit), None)
        if owner is None:
            main[key] = boxes[key]
        else:
            duplicates[key] = owner
    return main, duplicates


def link_score(a, b, o, colors=None):
    """Puntuación 0–1 de que la caja ``b`` sea la continuación de ``a``; None si no puede serlo."""
    ratio = max(_area(a), _area(b)) / min(_area(a), _area(b))
    if ratio > o["size_ratio"] ** 2:
        return None
    iou = _iou(a, b)
    shift = _center_shift(a, b)
    if iou < o["min_iou"] and shift > o["max_shift"]:
        return None
    if colors is not None and colors.get("verdict") == "different":
        return None
    return max(iou, 1 - shift / max(o["max_shift"], 1e-9) * .5)


def _match(previous, current, o, color_of):
    """Pares (anterior, actual) sin ambigüedad: el mejor de cada lado y con ventaja clara."""
    scores = {}
    for pk, pbox in previous.items():
        for ck, cbox in current.items():
            value = link_score(pbox, cbox, o, color_of(pk, ck))
            if value is not None:
                scores[(pk, ck)] = value
    links, ambiguous = [], []
    for (pk, ck), value in scores.items():
        rivals = [v for (p, c), v in scores.items() if (p == pk) != (c == ck)]
        best_row = max(v for (p, _), v in scores.items() if p == pk)
        best_col = max(v for (_, c), v in scores.items() if c == ck)
        if value < best_row or value < best_col:
            continue
        if any(v >= o["ambiguity"] * value for v in rivals):
            ambiguous.append((pk, ck))
            continue
        links.append((pk, ck, value))
    return links, ambiguous


def compute(c, color_signatures=None):
    """Comando `obra unit-tracks`: estancias de cada draga en fotos seguidas."""
    from .color_signature import similarity as color_similarity

    o = options(c)
    sample, _ = sample_context(c)
    run = active_run(c, sample)
    if not run:
        raise ValueError("Ejecuta la detección antes de seguir las dragas foto a foto.")
    entries = inventory(c).get("entries", [])
    detected = {e["id"]: e for e in entries if e["id"] in run["images"]}
    sequences = camera_sequences(list(detected.values()))
    gaps = auto_gap_minutes(camera_sequences(entries))
    colors = color_signatures or {}

    duplicates = {}

    def boxes_of(image_id):
        found = [b for b in run["images"][image_id].get("boxes", []) if b["class"] in o["classes"] and b.get("box")]
        main, dups = split_duplicates({(image_id, b["id"]): b["box"] for b in found},
                                      {(image_id, b["id"]): b.get("score", 0) for b in found}, o["duplicate_containment"])
        duplicates.update(dups)
        return main

    def color_of(a, b):
        sa = colors.get(a[0], {}).get(a[1])
        sb = colors.get(b[0], {}).get(b[1])
        return color_similarity(sa, sb) if sa and sb else None

    parent = {}

    def find(key):
        while parent.setdefault(key, key) != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    link_log, ambiguous_count = [], 0
    for (camera, day), photos in sorted(sequences.items(), key=lambda item: (item[0][0], str(item[0][1]))):
        limit = (o["max_gap_minutes"] or min(gaps.get(camera, DEFAULT_GAP_MINUTES), MAX_AUTO_GAP_MINUTES)) * 60
        # Fotos de la cámara ese día, con o sin draga: una foto sin draga en medio corta la estancia
        # salvo que se tolere (``skip``) y siga dentro del hueco máximo.
        timeline = [(moment, entry["id"], boxes_of(entry["id"])) for moment, entry in photos]
        for index, (moment, image_id, current) in enumerate(timeline):
            for key in current:
                find(key)
            if not current:
                continue
            linked = set()
            for back in range(1, o["skip"] + 2):
                if index - back < 0:
                    break
                p_moment, p_id, previous = timeline[index - back]
                if (moment - p_moment).total_seconds() > limit:
                    break
                # Saltando fotos, una caja de antes cuya estancia ya siguió en una foto posterior no puede
                # volver a continuar: si no, otra draga que llega a ese sitio se uniría a la estancia.
                later = {find(k) for _, _, boxes in timeline[index - back + 1:index] for k in boxes}
                previous = {k: v for k, v in previous.items() if find(k) not in later}
                waiting = {k: v for k, v in current.items() if k not in {ck for _, ck in linked}}
                if not previous or not waiting:
                    if previous and not waiting:
                        break
                    continue
                links, ambiguous = _match(previous, waiting, o, color_of)
                ambiguous_count += len(ambiguous)
                for pk, ck, value in links:
                    parent[find(ck)] = find(pk)
                    linked.add((pk, ck))
                    link_log.append({"from": list(pk), "to": list(ck), "score": round(value, 3),
                                     "minutes": round((moment - p_moment).total_seconds() / 60, 1),
                                     "skipped_photos": back - 1})
                if len({ck for _, ck in linked}) == len(current):
                    break

    reappear_count = _reappear(sequences, boxes_of, o, color_of, find, parent, link_log)
    for duplicate, owner in duplicates.items():
        parent[find(duplicate)] = find(owner)

    moments = {e["id"]: e.get("captured_at") for e in entries}
    shas = {image_id: value.get("source_sha256") for image_id, value in run["images"].items()}
    groups = defaultdict(list)
    for key in parent:
        groups[find(key)].append(key)
    tracks = []
    for members in groups.values():
        members.sort(key=lambda k: (moments.get(k[0]) or "", k))
        if len({m[0] for m in members}) < 2:
            continue  # una sola foto no es una estancia
        first, last = moments.get(members[0][0]), moments.get(members[-1][0])
        camera = (detected[members[0][0]].get("folder_hint") or ".")
        tracks.append({"camera": camera, "start": first, "end": last, "photos": len({m[0] for m in members}),
                       "members": [{"image_id": i, "detection_id": d, "source_sha256": shas.get(i)} for i, d in members]})
    tracks.sort(key=lambda t: (t["start"] or "", t["camera"]))
    for number, track in enumerate(tracks, start=1):
        track["id"] = f"E{number:04d}"
        track["evidence"] = (f"Seguida en {track['photos']} fotos seguidas de la cámara {track['camera']} "
                             f"entre {(track['start'] or '')[11:16]} y {(track['end'] or '')[11:16]} del {(track['start'] or '')[:10]}.")
    value = {"method": METHOD, "sample_id": run["sample_id"], "signature": run["signature"], "generated_at": now(),
             "color_signatures": bool(colors),
             "parameters": o, "auto_gap_minutes": {k: round(min(v, MAX_AUTO_GAP_MINUTES), 1) for k, v in sorted(gaps.items())},
             "summary": {"tracks": len(tracks), "tracked_detections": sum(len(t["members"]) for t in tracks),
                         "links": len(link_log), "ambiguous_steps": ambiguous_count,
                         "reappear_links": reappear_count, "duplicate_boxes": len(duplicates)},
             "tracks": tracks, "links": link_log}
    write_json(c["out"] / "unit-tracks.json", value)
    return value


def _reappear(sequences, boxes_of, o, color_of, find, parent, link_log):
    """Une estancias cortadas por fotos sin detección cuando la máquina reaparece en el mismo sitio."""
    if not o["reappear_minutes"]:
        return 0
    count = 0
    for (_, _), photos in sequences.items():
        timeline = [(moment, entry["id"], boxes_of(entry["id"])) for moment, entry in photos]
        members = defaultdict(list)
        for moment, _, current in timeline:
            for key, box in current.items():
                members[find(key)].append((moment, key, box))
        spans = {root: (items[0], items[-1]) for root, items in members.items()}
        candidates = []
        for a, (_, last) in spans.items():
            for b, (first, _) in spans.items():
                gap = (first[0] - last[0]).total_seconds() / 60
                if a == b or not 0 < gap <= o["reappear_minutes"]:
                    continue
                if len({k[0] for _, k, _ in members[a]}) < 2 and len({k[0] for _, k, _ in members[b]}) < 2:
                    continue  # dos detecciones sueltas (p. ej. hierba confundida) no arman una estancia
                if _iou(last[2], first[2]) < o["reappear_iou"]:
                    continue
                if max(_area(last[2]), _area(first[2])) / min(_area(last[2]), _area(first[2])) > o["size_ratio"] ** 2:
                    continue
                colors = color_of(last[1], first[1])
                if colors is not None and colors.get("verdict") == "different":
                    continue
                # Nadie más ocupó ese sitio mientras tanto: si no, podría ser otra máquina.
                busy = any(last[0] < moment < first[0] and _iou(box, last[2]) >= o["min_iou"]
                           for root, items in members.items() if root not in (a, b) for moment, _, box in items)
                if not busy:
                    candidates.append((a, b, _iou(last[2], first[2]), gap, last, first))
        for a, b, value, gap, last, first in candidates:
            if sum(1 for x in candidates if x[0] == a) > 1 or sum(1 for x in candidates if x[1] == b) > 1:
                continue  # más de una opción: no se adivina
            parent[find(b)] = find(a)
            count += 1
            link_log.append({"from": list(last[1]), "to": list(first[1]), "score": round(value, 3),
                             "minutes": round(gap, 1), "skipped_photos": None, "kind": "reappear"})
    return count


def load(c, run):
    value = read_json(c["out"] / "unit-tracks.json", {})
    if value.get("method") != METHOD or (value.get("sample_id"), value.get("signature")) != (run["sample_id"], run["signature"]):
        return None
    return value
