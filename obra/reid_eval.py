"""Evaluación de la búsqueda visual de dragas contra una referencia de identidad independiente.

Ordena con una sola señal elegida: forma (coseno del índice DINOv2, por defecto), color
(firma de color) o mixto (la misma mezcla que el visor). No lee reid-review.json ni el orden de
``similar_photos``, porque esas sugerencias ya priorizan grupos revisados y la medición
sería circular. Las métricas de detección se calculan en otro módulo y no se mezclan aquí.
"""

import math
from collections import Counter, defaultdict

from .color_signature import METHOD as COLOR_METHOD
from .color_signature import similarity as color_similarity
from .reid import COLOR_INDEX, COLOR_WEIGHT, METHOD, _shape_score, build_color_index, gallery
from .storage import now, read_json, write_json

TOP_K = (1, 5)


def _rate(hits, total):
    return None if total == 0 else round(hits / total, 4)


def _reference(run, by_detection, reference):
    context = (run["sample_id"], run["signature"])
    if (reference.get("sample_id"), reference.get("signature")) != context:
        raise ValueError("La referencia de identidad corresponde a otra muestra o corrida de detección.")
    labels, seen = {}, set()
    for item in reference.get("observations", []):
        key = (item.get("image_id"), str(item.get("detection_id")))
        unit = str(item.get("unit_id") or "").strip()
        evidence = str(item.get("evidence") or "").strip()
        if not unit and not evidence:
            continue  # Sin etiquetar en la plantilla: queda fuera de la galería evaluada.
        if unit == "no-es-maquina":
            continue  # Detección falsa: cuenta en `unit-evaluate`, no es una unidad a buscar.
        if not unit or not evidence:
            raise ValueError(f"Cada observación necesita unit_id y evidence: {key[0]}/{key[1]}")
        if key in seen:
            raise ValueError(f"Observación repetida en la referencia: {key[0]}/{key[1]}")
        seen.add(key)
        if key not in by_detection:
            raise ValueError(f"La referencia menciona una draga que no está en la corrida activa: {key[0]}/{key[1]}")
        entry, sha, _ = by_detection[key]
        if item.get("source_sha256") != sha:
            raise ValueError(f"La foto cambió desde que se etiquetó: {entry['path']}")
        labels[key] = {"unit_id": unit, "camera": item.get("camera"), "evidence": evidence}
    return labels


def _cosine(a, b):
    return max(-1.0, min(1.0, math.fsum(x * y for x, y in zip(a, b, strict=True))))


def _average_precision(relevance):
    hits, total = 0, 0.0
    for position, relevant in enumerate(relevance, start=1):
        if relevant:
            hits += 1
            total += hits / position
    return None if hits == 0 else total / hits


def _summary(results):
    queries = [r for r in results if r["positives"] > 0]
    out = {"queries": len(queries), "queries_without_positive": len(results) - len(queries)}
    for k in TOP_K:
        out[f"top{k}"] = _rate(sum(r["rank"] is not None and r["rank"] <= k for r in queries), len(queries))
    aps = [r["average_precision"] for r in queries]
    out["mAP"] = None if not aps else round(math.fsum(aps) / len(aps), 4)
    return out


def reference_template(c, output):
    """Escribe una plantilla con todas las dragas de la corrida activa para etiquetar a mano."""
    if output.exists():
        raise ValueError(f"No se sobrescribe una referencia existente: {output}")
    run, observations = gallery(c)
    template = {"sample_id": run["sample_id"], "signature": run["signature"],
                "instructions": "Completa unit_id y evidence (placa, número, calcomanía) solo cuando la unidad sea verificable; las filas vacías se ignoran.",
                "observations": [{"image_id": entry["id"], "detection_id": box["id"], "source_sha256": sha,
                                  "path": entry["path"], "captured_date": entry.get("captured_date"),
                                  "camera": None, "unit_id": "", "evidence": ""}
                                 for entry, sha, box in observations]}
    write_json(output, template)
    return {"template": str(output), "detections": len(observations)}


RANKINGS = {"forma": "cosine-only", "color": "color-only", "mixto": "color+shape"}


def evaluate(c, reference, ranking="forma"):
    if ranking not in RANKINGS:
        raise ValueError("Orden desconocido: usa forma, color o mixto.")
    run, observations = gallery(c)
    context = (run["sample_id"], run["signature"])
    by_detection = {(entry["id"], box["id"]): (entry, sha, box) for entry, sha, box in observations}
    labels = _reference(run, by_detection, reference)
    vectors, colors = {}, {}
    if ranking in ("forma", "mixto"):
        index = read_json(c["out"] / "reid-index.json", {})
        if (index.get("sample_id"), index.get("signature")) != context or index.get("method") != METHOD:
            raise ValueError("Actualiza el índice visual de las dragas antes de evaluar.")
        vectors = {key: index["vectors"].get(key[0], {}).get(key[1]) for key in labels}
    if ranking in ("color", "mixto"):
        index = read_json(c["out"] / COLOR_INDEX, {})
        if (index.get("sample_id"), index.get("signature")) != context or index.get("method") != COLOR_METHOD:
            build_color_index(c)
            index = read_json(c["out"] / COLOR_INDEX, {})
        colors = {key: index["colors"].get(key[0], {}).get(key[1]) for key in labels}
    missing = sorted(f"{k[0]}/{k[1]}" for k in labels
                     if (ranking != "color" and not vectors.get(k)) or (ranking != "forma" and not colors.get(k)))
    if missing:
        raise ValueError("Faltan recortes indexados para: " + ", ".join(missing))

    def score(a, b):
        if ranking == "forma":
            return _cosine(vectors[a], vectors[b])
        color = color_similarity(colors[a], colors[b])
        color = color["score"] if color else 0.0
        if ranking == "color":
            return color
        return COLOR_WEIGHT * color + (1 - COLOR_WEIGHT) * _shape_score(_cosine(vectors[a], vectors[b]))

    units = Counter(label["unit_id"] for label in labels.values())
    results, confusion = [], defaultdict(Counter)
    for query, label in sorted(labels.items()):
        q_entry, q_sha, _ = by_detection[query]
        candidates = []
        for key, other in labels.items():
            entry, sha, _ = by_detection[key]
            # Otra detección de la misma foto (o de una copia idéntica) no cuenta como búsqueda.
            if entry["id"] == q_entry["id"] or sha == q_sha:
                continue
            same_day = bool(q_entry.get("captured_date")) and entry.get("captured_date") == q_entry.get("captured_date")
            candidates.append((-score(query, key), entry["path"], key, other["unit_id"], same_day))
        candidates.sort()
        relevance = [unit == label["unit_id"] for _, _, _, unit, _ in candidates]
        rank = next((i for i, hit in enumerate(relevance, start=1) if hit), None)
        ap = _average_precision(relevance)
        cross = [(unit == label["unit_id"]) for _, _, _, unit, same_day in candidates if not same_day]
        cross_rank = next((i for i, hit in enumerate(cross, start=1) if hit), None)
        if candidates:
            confusion[label["unit_id"]][candidates[0][3]] += 1
        results.append({
            "image_id": query[0], "detection_id": query[1], "path": q_entry["path"], "unit_id": label["unit_id"],
            "positives": sum(relevance), "rank": rank, "average_precision": None if ap is None else round(ap, 4),
            "top1_unit": candidates[0][3] if candidates else None,
            "top1_similarity": round(-candidates[0][0], 4) if candidates else None,
            "cross_day_positives": sum(cross), "cross_day_rank": cross_rank,
        })

    cross_day = [r for r in results if r["cross_day_positives"] > 0]
    report = {
        "method": {"forma": METHOD, "color": COLOR_METHOD, "mixto": f"{COLOR_METHOD}+{METHOD}"}[ranking],
        "ranking": RANKINGS[ranking], "generated_at": now(),
        "sample_id": run["sample_id"], "signature": run["signature"],
        "gallery": {"labeled_detections": len(labels), "units": len(units),
                    "units_with_one_observation": sum(n == 1 for n in units.values()),
                    "unlabeled_detections": len(by_detection) - len(labels)},
        "metrics": _summary(results),
        "cross_day": {"queries": len(cross_day),
                      **{f"top{k}": _rate(sum(r["cross_day_rank"] is not None and r["cross_day_rank"] <= k for r in cross_day), len(cross_day)) for k in TOP_K}},
        "confusion": {unit: dict(sorted(row.items())) for unit, row in sorted(confusion.items())},
        "queries": results,
        "limits": "Galería cerrada: solo detecciones etiquetadas. Sin unidades distintas del mismo tipo, top-k no mide confusiones. Una similitud alta sugiere, no confirma, identidad.",
    }
    name = "reid-evaluation.json" if ranking == "forma" else f"reid-evaluation-{ranking}.json"
    write_json(c["out"] / name, report)
    return report
