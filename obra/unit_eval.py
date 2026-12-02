"""Medición de «¿es la misma máquina?» contra una referencia etiquetada a mano.

Usa el mismo formato de referencia que ``reid-evaluate`` (``observations`` con ``unit_id`` y
``evidence``). Además acepta ``unit_id = "no-es-maquina"`` para detecciones falsas (hierba,
vallas, un camión) y una lista ``same_unknown`` con pares de unidades que no se pueden
comparar (por ejemplo, la CAT de marzo y la de abril cuando no hay placa que lo confirme).

Mide por separado lo que el sistema afirma con distintas fuerzas:

- **Seguida foto a foto** (``unit-tracks``): pares de detecciones dentro de una misma estancia
  que en realidad son máquinas distintas (debe ser 0), detecciones falsas que entran en una
  estancia, qué parte de las máquinas reales queda seguida y en cuántas estancias se parte cada
  máquina en un día.
- **Colores coinciden** (firma de color): con qué frecuencia lo dice para la misma máquina y
  para máquinas distintas, el mismo día y entre días.

La búsqueda (top-1, mAP, entre días) la mide ``reid-evaluate`` con la misma referencia.
"""
import itertools
from collections import Counter, defaultdict

from .color_signature import METHOD as COLOR_METHOD
from .color_signature import similarity as color_similarity
from .reid import COLOR_INDEX, build_color_index, gallery
from .storage import now, read_json, write_json
from .unit_tracks import load as load_tracks

NOT_MACHINE = "no-es-maquina"


def _labels(run, by_detection, reference):
    if (reference.get("sample_id"), reference.get("signature")) != (run["sample_id"], run["signature"]):
        raise ValueError("La referencia corresponde a otra muestra o corrida de detección.")
    labels = {}
    for item in reference.get("observations", []):
        key = (item.get("image_id"), str(item.get("detection_id")))
        unit = str(item.get("unit_id") or "").strip()
        if not unit:
            continue
        if key not in by_detection:
            raise ValueError(f"La referencia menciona una draga que no está en la corrida activa: {key[0]}/{key[1]}")
        if item.get("source_sha256") != by_detection[key][1]:
            raise ValueError(f"La foto cambió desde que se etiquetó: {by_detection[key][0]['path']}")
        labels[key] = unit
    return labels


def evaluate(c, reference):
    run, observations = gallery(c)
    by_detection = {(entry["id"], box["id"]): (entry, sha, box) for entry, sha, box in observations}
    labels = _labels(run, by_detection, reference)
    unknown = {frozenset(pair) for pair in reference.get("same_unknown", [])}
    real = {k: u for k, u in labels.items() if u != NOT_MACHINE}
    day = {k: by_detection[k][0].get("captured_date") for k in labels}

    tracks = load_tracks(c, run)
    if tracks is None:
        raise ValueError("Ejecuta `obra unit-tracks` antes de medir.")
    stay_of = {(m["image_id"], m["detection_id"]): t["id"] for t in tracks["tracks"] for m in t["members"]}
    pairs = wrong = false_inside = 0
    mixed = []
    for track in tracks["tracks"]:
        keys = [(m["image_id"], m["detection_id"]) for m in track["members"]]
        false_inside += sum(labels.get(k) == NOT_MACHINE for k in keys)
        units = [real[k] for k in keys if k in real]
        for a, b in itertools.combinations(units, 2):
            pairs += 1
            wrong += a != b
        if len(set(units)) > 1:
            mixed.append({"stay": track["id"], "units": sorted(set(units))})
    pieces = defaultdict(set)
    for key, unit in real.items():
        if key in stay_of:
            pieces[(unit, day[key])].add(stay_of[key])

    color_index = read_json(c["out"] / COLOR_INDEX, {})
    if (color_index.get("sample_id"), color_index.get("signature")) != (run["sample_id"], run["signature"]) \
            or color_index.get("method") != COLOR_METHOD:
        build_color_index(c)
        color_index = read_json(c["out"] / COLOR_INDEX, {})
    colors = color_index.get("colors", {})
    verdicts = Counter()
    for a, b in itertools.combinations(sorted(real), 2):
        if a[0] == b[0] or frozenset((real[a], real[b])) in unknown:
            continue
        result = color_similarity(colors.get(a[0], {}).get(a[1]), colors.get(b[0], {}).get(b[1]))
        if result:
            same = "misma_maquina" if real[a] == real[b] else "maquinas_distintas"
            when = "mismo_dia" if day[a] == day[b] else "otro_dia"
            verdicts[(same, when, result["verdict"])] += 1
    color = {}
    for same in ("misma_maquina", "maquinas_distintas"):
        for when in ("mismo_dia", "otro_dia"):
            total = sum(v for (s, w, _), v in verdicts.items() if s == same and w == when)
            if total:
                color[f"{same}/{when}"] = {"pares": total, **{v: round(verdicts[(same, when, v)] / total, 4)
                                                              for v in ("same", "close", "different")}}

    report = {
        "generated_at": now(), "sample_id": run["sample_id"], "signature": run["signature"],
        "tracks_method": tracks["method"],
        "reference": {"labeled": len(labels), "machines": len(real), "not_machine": len(labels) - len(real),
                      "units": len(set(real.values())), "unlabeled": len(by_detection) - len(labels)},
        "tracked": {"stays": len(tracks["tracks"]), "pairs_in_same_stay": pairs, "wrong_pairs": wrong,
                    "mixed_stays": mixed, "false_detections_in_stays": false_inside,
                    "machines_tracked": sum(k in stay_of for k in real),
                    "coverage": round(sum(k in stay_of for k in real) / len(real), 4) if real else None,
                    "stays_per_machine_day": round(sum(len(v) for v in pieces.values()) / len(pieces), 2) if pieces else None},
        "color_verdict": color,
        "limits": ("La referencia la hace una persona mirando las fotos. Entre días, «misma máquina» "
                   "es aparente (mismo modelo y color, presencia seguida) salvo que haya placa o número."),
    }
    write_json(c["out"] / "unit-evaluation.json", report)
    return report
