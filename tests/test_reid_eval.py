import pytest

from obra.inventory import scan
from obra.storage import read_json, write_json
from test_pipeline import reviewed, workspace  # noqa: F401  (fixture)


def draga_fixture(c):
    from obra.reid import METHOD

    scan(c)
    sample = reviewed(c)
    review_path = c["out"] / "reviews" / f"{sample['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["vagoneta", "draga"]
    write_json(review_path, review)
    entries = {e["path"]: e for e in sample["entries"]}
    context = {"sample_id": sample["id"], "signature": "unit-fixture"}
    write_json(c["out"] / "run.json", {
        **context, "parameters": {"classes": ["draga", "vagoneta"]},
        "images": {e["id"]: {"source_sha256": e["sha256"], "boxes": [{"id": "0", "class": "draga"}]}
                   for e in sample["entries"]},
    })
    a, dup, b, d, u = (entries[p] for p in ("view-a/20260101_120000.jpg", "view-b/20260101_120000.jpg",
                                            "view-a/20260101_120500.jpg", "view-a/20260101_150000.jpg", "view-a/unknown.jpg"))
    vectors = {a["id"]: [1.0, 0.0], dup["id"]: [1.0, 0.0], b["id"]: [0.8, 0.6], d["id"]: [0.9, 0.4359], u["id"]: [0.0, 1.0]}
    write_json(c["out"] / "reid-index.json", {**context, "method": METHOD,
                                               "vectors": {k: {"0": v} for k, v in vectors.items()}})

    def observation(entry, unit, evidence="Número de unidad visible"):
        return {"image_id": entry["id"], "detection_id": "0", "source_sha256": entry["sha256"],
                "unit_id": unit, "evidence": evidence, "camera": "view-a"}

    return context, (a, b, d, u), observation


def test_reid_evaluation_uses_cosine_only_and_reports_confusions(workspace):  # noqa: F811
    from obra.reid_eval import evaluate

    _, c = workspace
    context, (a, b, d, u), observation = draga_fixture(c)
    reference = {**context, "observations": [observation(a, "D-1"), observation(b, "D-1"),
                                             observation(d, "D-2"), observation(u, "D-2")]}
    # Un grupo revisado no debe alterar la medición: evaluar con ese orden sería circular.
    write_json(c["out"] / "reid-review.json", {**context, "groups": [{
        "status": "confirmed", "evidence": "Fixture", "unit_id": "D-1",
        "members": [{"image_id": e["id"], "detection_id": "0", "source_sha256": e["sha256"]} for e in (a, d)]}]})
    report = evaluate(c, reference)
    assert report["ranking"] == "cosine-only"
    assert report["metrics"] == {"queries": 4, "queries_without_positive": 0, "top1": 0.0, "top5": 1.0, "mAP": 0.4583}
    assert report["confusion"] == {"D-1": {"D-2": 2}, "D-2": {"D-1": 2}}
    assert report["cross_day"] == {"queries": 2, "top1": 0.5, "top5": 1.0}
    assert report["gallery"]["unlabeled_detections"] == 1
    assert read_json(c["out"] / "reid-evaluation.json")["metrics"] == report["metrics"]


def test_reid_evaluation_returns_null_without_denominator(workspace):  # noqa: F811
    from obra.reid_eval import evaluate

    _, c = workspace
    context, (a, b, _, _), observation = draga_fixture(c)
    report = evaluate(c, {**context, "observations": [observation(a, "D-1"), observation(b, "D-2")]})
    assert report["metrics"] == {"queries": 0, "queries_without_positive": 2, "top1": None, "top5": None, "mAP": None}
    assert report["cross_day"] == {"queries": 0, "top1": None, "top5": None}


def test_reid_reference_requires_evidence_and_current_photos(workspace):  # noqa: F811
    from obra.reid_eval import evaluate

    _, c = workspace
    context, (a, b, _, _), observation = draga_fixture(c)
    with pytest.raises(ValueError, match="evidence"):
        evaluate(c, {**context, "observations": [observation(a, "D-1", evidence=" ")]})
    stale = observation(b, "D-1")
    stale["source_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="cambió"):
        evaluate(c, {**context, "observations": [observation(a, "D-1"), stale]})
    with pytest.raises(ValueError, match="otra muestra"):
        evaluate(c, {**context, "signature": "old", "observations": []})


def test_reid_template_lists_active_dragas_and_never_overwrites(workspace, tmp_path):  # noqa: F811
    from obra.reid_eval import reference_template

    _, c = workspace
    context, _, _ = draga_fixture(c)
    output = tmp_path / "reid-reference.json"
    assert reference_template(c, output)["detections"] == 5
    template = read_json(output)
    assert (template["sample_id"], template["signature"]) == (context["sample_id"], context["signature"])
    assert all(o["unit_id"] == "" and o["evidence"] == "" for o in template["observations"])
    with pytest.raises(ValueError, match="sobrescribe"):
        reference_template(c, output)


def test_filled_template_skips_blank_rows(workspace, tmp_path):  # noqa: F811
    from obra.reid_eval import evaluate, reference_template

    _, c = workspace
    draga_fixture(c)
    output = tmp_path / "reid-reference.json"
    reference_template(c, output)
    template = read_json(output)
    for row in template["observations"][:2]:
        row.update(unit_id="D-1", evidence="Calcomanía lateral")
    report = evaluate(c, template)
    assert report["gallery"]["labeled_detections"] == 2
