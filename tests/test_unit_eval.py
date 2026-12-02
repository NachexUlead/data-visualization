"""Medición de «misma máquina» contra una referencia a mano: estancias puras, falsas fuera, color."""
from obra.storage import read_json
from test_unit_tracks import A, B, tracks_workspace


def reference_for(c, labels):
    run = read_json(c["out"] / "run.json")
    return {"sample_id": run["sample_id"], "signature": run["signature"], "same_unknown": [],
            "observations": [{"image_id": i, "detection_id": d, "source_sha256": run["images"][i]["source_sha256"],
                              "unit_id": unit, "evidence": "revisión visual"} for (i, d), unit in labels.items()]}


def test_unit_evaluation_counts_mixed_stays_and_false_detections(tmp_path):
    from obra.unit_eval import evaluate
    from obra.unit_tracks import compute

    c, e = tracks_workspace(tmp_path, {
        "20260310_080000.jpg": [A, B], "20260310_080500.jpg": [A, B], "20260310_081000.jpg": [A, B]})
    compute(c)
    ids = [e[n]["id"] for n in sorted(e)]
    labels = {(ids[0], "0"): "CAT-1", (ids[1], "0"): "CAT-1", (ids[2], "0"): "CAT-2",  # un error a propósito
              (ids[0], "1"): "no-es-maquina", (ids[1], "1"): "RETRO-1", (ids[2], "1"): "RETRO-1"}
    value = evaluate(c, reference_for(c, labels))
    assert value["tracked"]["wrong_pairs"] == 2 and len(value["tracked"]["mixed_stays"]) == 1
    assert value["tracked"]["false_detections_in_stays"] == 1
    assert value["tracked"]["machines_tracked"] == 5 and value["tracked"]["coverage"] == 1.0
    assert value["reference"] == {"labeled": 6, "machines": 5, "not_machine": 1, "units": 3, "unlabeled": 0}
    assert read_json(c["out"] / "unit-evaluation.json")["tracked"] == value["tracked"]
