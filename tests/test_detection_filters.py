"""Zones of interest and temporal consistency on synthetic detections; never project photographs."""
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from obra.analysis import prepare_sample
from obra.api import create_app
from obra.detection_filters import evaluate, filter_report, inside, parse_config
from obra.inventory import scan
from obra.storage import read_json, settings, write_json

# A road along the top of the photo; the work site is the lower 60 %.
SITE = [[0, .4], [1, .4], [1, 1], [0, 1]]
ON_ROAD = [.1, .05, .3, .3]      # center y = 0.175, outside the site
ON_SITE = [.4, .5, .6, .8]
PARKED = [.7, .6, .9, .9]        # same place every day


def entry(image_id, at=None, date=None, path=None):
    return {"id": image_id, "path": path or f"cam/{image_id}.jpg", "captured_at": at,
            "captured_date": date or (at[:10] if at else None)}


def box(box_id, cls, coords, score=.9):
    return {"id": box_id, "class": cls, "score": score, "box": coords}


def test_point_in_polygon_counts_edges_inside():
    square = [[0, 0], [1, 0], [1, 1], [0, 1]]
    assert inside((.5, .5), square) and inside((1, .5), square) and not inside((1.2, .5), square)
    triangle = [[0, 0], [1, 0], [0, 1]]
    assert inside((.2, .2), triangle) and not inside((.8, .8), triangle)


def test_config_is_validated_and_rotated_zone_is_converted():
    assert parse_config(None) is None
    value = parse_config({"views": [{"id": "v3", "zone": [[0, 0], [.5, 0], [.5, .5]], "zone_rotation": 180}]})
    assert value["views"][0]["zone"] == [[1, 1], [.5, 1], [.5, .5]]
    for bad in ({"views": [{"id": "a", "zone": [[0, 0], [1, 1]]}]},
                {"views": [{"id": "a", "zone": [[0, 0], [1, 0], [2, 1]]}]},
                {"views": [{"id": "a"}, {"id": "a"}]},
                {"views": [{"id": "a", "from_date": "2026-05-01", "to_date": "2026-04-01"}]},
                {"views": [{"id": "a", "zone_rotation": 90}]},
                {"isolated": {"window_hours": 0}},
                {"static": {"min_days": 1}}):
        with pytest.raises(ValueError):
            parse_config(bad)


def test_zone_applies_only_to_its_view_dates_and_classes():
    entries = [entry("old", "2026-02-01T09:00:00-06:00"), entry("new", "2026-03-10T09:00:00-06:00")]
    images = {"old": {"boxes": [box("0", "vagoneta", ON_ROAD)]},
              "new": {"boxes": [box("0", "vagoneta", ON_ROAD), box("1", "draga", ON_ROAD), box("2", "vagoneta", ON_SITE)]}}
    config = {"views": [{"id": "proeri-v3", "from_date": "2026-03-01", "to_date": "2026-04-30",
                         "zone": SITE, "zone_classes": ["vagoneta"]}]}
    labels = evaluate(entries, images, config)
    new = labels["images"]["new"]
    assert new["view_id"] == "proeri-v3"
    assert new["boxes"]["0"]["status"] == "outside_zone" and "proeri-v3" in new["boxes"]["0"]["reason"]
    assert new["boxes"]["1"]["status"] == "kept"  # dragas are not limited by this zone
    assert new["boxes"]["2"]["status"] == "kept"
    assert labels["images"]["old"] == {"view_id": None, "boxes": {"0": {"status": "kept", "reason": None}}}
    assert labels["summary"]["vagoneta"] == {"kept": 2, "outside_zone": 1, "static": 0, "isolated": 0}
    assert labels["views"][0]["photos"] == 1


def test_same_box_on_many_days_is_a_fixed_object():
    entries = [entry(f"d{d}", f"2026-03-0{d}T10:00:00-06:00") for d in range(1, 6)]
    images = {f"d{d}": {"boxes": [box("0", "vagoneta", [v + .002 * d for v in PARKED[:2]] + PARKED[2:]),
                                  box("1", "draga", [.1 + .1 * d, .5, .2 + .1 * d, .7])]} for d in range(1, 6)}
    labels = evaluate(entries, images, {"static": {"min_days": 4, "iou": .85}})
    for d in range(1, 6):
        boxes = labels["images"][f"d{d}"]["boxes"]
        assert boxes["0"]["status"] == "static" and "5 días" in boxes["0"]["reason"]
        assert boxes["1"]["status"] == "kept"  # the draga moves
    short = evaluate(entries[:3], {k: images[k] for k in ("d1", "d2", "d3")}, {"static": {"min_days": 4}})
    assert short["images"]["d1"]["boxes"]["0"]["status"] == "kept"


def test_lone_draga_is_doubtful_only_when_nearby_photos_exist():
    entries = [entry("a", "2026-03-01T08:00:00-06:00"), entry("b", "2026-03-01T09:00:00-06:00"),
               entry("c", "2026-03-01T10:00:00-06:00"), entry("far", "2026-03-05T10:00:00-06:00"),
               entry("p1", "2026-03-07T08:00:00-06:00"), entry("p2", "2026-03-07T08:30:00-06:00"),
               entry("undated")]
    images = {"a": {"boxes": []}, "b": {"boxes": [box("0", "draga", ON_SITE)]}, "c": {"boxes": []},
              "far": {"boxes": [box("0", "draga", ON_SITE)]},
              "p1": {"boxes": [box("0", "draga", ON_SITE)]}, "p2": {"boxes": [box("0", "draga", ON_SITE)]},
              "undated": {"boxes": [box("0", "draga", ON_SITE)]}}
    labels = evaluate(entries, images, {"isolated": {"classes": ["draga"], "window_hours": 3}})
    status = {k: v["boxes"].get("0", {}).get("status") for k, v in labels["images"].items()}
    assert status["b"] == "isolated"
    assert "2 fotos" in labels["images"]["b"]["boxes"]["0"]["reason"]
    assert status["far"] == "kept"       # nothing to compare with
    assert status["p1"] == status["p2"] == "kept"
    assert status["undated"] == "kept"


def test_neighbors_must_be_from_the_same_view_and_survive_the_zone():
    entries = [entry("x", "2026-03-01T08:00:00-06:00", path="v1/x.jpg"),
               entry("y", "2026-03-01T08:30:00-06:00", path="v2/y.jpg"),
               entry("z", "2026-03-01T09:00:00-06:00", path="v2/z.jpg")]
    images = {"x": {"boxes": [box("0", "draga", ON_SITE)]}, "y": {"boxes": [box("0", "draga", ON_ROAD)]},
              "z": {"boxes": [box("0", "draga", ON_SITE)]}}
    config = {"views": [{"id": "v1", "path_glob": "v1/*"}, {"id": "v2", "path_glob": "v2/*", "zone": SITE}],
              "isolated": {"window_hours": 2}}
    labels = evaluate(entries, images, config)
    assert labels["images"]["x"]["boxes"]["0"]["status"] == "kept"      # alone in v1, no photos to compare
    assert labels["images"]["y"]["boxes"]["0"]["status"] == "outside_zone"
    assert labels["images"]["z"]["boxes"]["0"]["status"] == "isolated"  # y's draga was outside the zone


@pytest.fixture
def obra(tmp_path):
    root = tmp_path / "source" / "camara"
    root.mkdir(parents=True)
    names = ["20260310_080000", "20260310_083000", "20260310_090000", "20260311_090000"]
    for i, name in enumerate(names):
        Image.new("RGB", (16, 12), (i * 40, 10, 10)).save(root / f"{name}.jpg")
    path = tmp_path / "config.json"
    write_json(path, {"images_root": str(root.parent), "output_dir": "results",
                      "detection_filters": {"views": [{"id": "calzada", "zone": SITE, "zone_classes": ["vagoneta"]}],
                                            "isolated": {"classes": ["draga"], "window_hours": 3}}})
    c = settings(path, True)
    scan(c)
    sample = prepare_sample(c, 12)
    review_path = c["out"] / "reviews" / f"{sample['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["vagoneta", "draga"]
    write_json(review_path, review)
    ids = {e["path"].split("/")[-1][:-4]: e for e in sample["entries"]}
    images = {
        "20260310_080000": [box("0", "vagoneta", ON_ROAD), box("1", "vagoneta", ON_SITE)],
        "20260310_083000": [box("0", "draga", ON_SITE)],
        "20260310_090000": [],
        "20260311_090000": [box("0", "draga", ON_SITE)],
    }
    run = {"signature": "fixture", "sample_id": sample["id"],
           "parameters": {"classes": ["draga", "vagoneta"], "confidence": .25, "weights_name": "fixture.pt"},
           "images": {ids[name]["id"]: {"boxes": boxes} for name, boxes in images.items()}}
    write_json(c["out"] / "run.json", run)
    return path, c, ids


def test_timeline_marks_each_box_and_activity_uses_only_kept_boxes(obra):
    path, _, ids = obra
    client = TestClient(create_app(path))
    detection = client.get("/api/timeline").json()["detection"]
    first = detection["images"][ids["20260310_080000"]["id"]]
    assert first["view_id"] == "calzada"
    assert [b["filter"]["status"] for b in first["boxes"]] == ["outside_zone", "kept"]
    assert detection["images"][ids["20260310_083000"]["id"]]["boxes"][0]["filter"]["status"] == "isolated"
    assert detection["filters"]["configured"] is True
    assert detection["filters"]["summary"]["draga"]["isolated"] == 1

    clean = client.get("/api/activity").json()
    day = clean["days"][0]["by_class"]
    assert day["vagoneta"]["max_simultaneous"] == 1 and day["draga"]["photos"] == 0
    assert clean["filters"]["removed"] == {"draga": {"isolated": 1}, "vagoneta": {"outside_zone": 1}}
    assert clean["days"][1]["by_class"]["draga"]["photos"] == 1  # alone that day, nothing to compare
    everything = client.get("/api/activity", params={"include_filtered": True}).json()
    assert everything["parameters"]["include_filtered"] is True
    assert everything["days"][0]["by_class"]["vagoneta"]["max_simultaneous"] == 2
    assert everything["days"][0]["by_class"]["draga"]["photos"] == 1
    csv = client.get("/api/activity.csv", params={"include_filtered": True}).text.lstrip("﻿").splitlines()
    assert csv[1].startswith("2026-03-10;3;3;1;1;")


def test_broken_filter_config_does_not_hide_the_photos(obra):
    path, _, ids = obra
    config = read_json(path)
    config["detection_filters"] = {"views": [{"id": "x", "zone": [[0, 0]]}]}
    write_json(path, config)
    detection = TestClient(create_app(path)).get("/api/timeline").json()["detection"]
    assert detection["filters"]["configured"] is False and "polígono" in detection["filters"]["error"]
    assert all("filter" not in b for r in detection["images"].values() for b in r["boxes"])
    assert TestClient(create_app(path)).get("/api/activity").json()["days"][0]["by_class"]["vagoneta"]["max_simultaneous"] == 2


def test_report_compares_precision_before_and_after_on_annotated_photos(obra):
    path, c, ids = obra
    for name, boxes in {"20260310_080000": {"vagoneta": [ON_SITE], "draga": []},
                        "20260310_083000": {"vagoneta": [], "draga": []}}.items():
        e = ids[name]
        write_json(c["out"] / "annotations" / f"{e['id']}.json",
                   {"source_key": e["sha256"], "boxes_by_class": boxes, "complete": True})
    report = filter_report(settings(path, True))
    assert report["annotated_images"] == 2
    assert report["before"]["vagoneta"]["false_positives"] == 1 and report["after"]["vagoneta"]["false_positives"] == 0
    assert report["before"]["draga"]["false_positives"] == 1 and report["after"]["draga"]["false_positives"] == 0
    assert report["after"]["vagoneta"]["precision"] == 1
    assert {(r["class"], r["status"]) for r in report["removed"]} == {("vagoneta", "outside_zone"), ("draga", "isolated")}


def test_report_needs_a_filter_config(tmp_path, obra):
    path, c, _ = obra
    config = read_json(path)
    del config["detection_filters"]
    write_json(path, config)
    with pytest.raises(ValueError, match="detection_filters"):
        filter_report(settings(path, True))


def test_cli_writes_the_filter_report(obra, monkeypatch, capsys):
    import json
    import sys
    from obra.cli import main
    path, c, _ = obra
    monkeypatch.setattr(sys, "argv", ["obra", "--config", str(path), "detection-filter-report"])
    main()
    printed = json.loads(capsys.readouterr().out)
    assert printed["removed_boxes"] == 2
    assert read_json(c["out"] / "filter-report.json")["summary"]["vagoneta"]["outside_zone"] == 1


def test_second_box_on_the_same_machine_is_a_duplicate():
    # proeri: SiteSense marks the excavator twice, the arm alone and arm plus barriers below.
    entries = [entry("a", "2026-03-27T08:00:00-06:00")]
    images = {"a": {"boxes": [box("0", "draga", [.40, .30, .50, .50], .57),
                              box("1", "draga", [.39, .30, .51, .70], .39),   # contains box 0
                              box("2", "draga", [.70, .30, .80, .50], .30),   # another excavator, apart
                              box("3", "vagoneta", [.71, .30, .80, .50], .26),  # same mini excavator, other class
                              box("4", "vagoneta", [.10, .30, .30, .45], .80)]}}
    labels = evaluate(entries, images, {"duplicates": {}})["images"]["a"]["boxes"]
    assert [labels[k]["status"] for k in "01234"] == ["kept", "duplicate", "kept", "duplicate", "kept"]
    assert labels["1"]["duplicate_of"] == "0" and labels["3"]["duplicate_of"] == "2"
    assert "draga" in labels["3"]["reason"]
    off = evaluate(entries, images, {"duplicates": False})
    assert "duplicate" not in off["summary"]["draga"]
    assert evaluate(entries, images, {})["summary"]["draga"] == {"kept": 3, "outside_zone": 0, "static": 0, "isolated": 0}


def test_duplicate_of_a_box_outside_the_zone_is_not_hidden_twice():
    entries = [entry("a", "2026-03-27T08:00:00-06:00")]
    images = {"a": {"boxes": [box("0", "vagoneta", [.10, .05, .30, .30], .9),
                              box("1", "vagoneta", [.12, .06, .28, .28], .5)]}}
    labels = evaluate(entries, images, {"views": [{"id": "v", "zone": SITE}], "duplicates": {}})["images"]["a"]["boxes"]
    assert labels["0"]["status"] == labels["1"]["status"] == "outside_zone"


def test_min_confidence_per_class():
    entries = [entry("a", "2026-03-27T08:00:00-06:00")]
    images = {"a": {"boxes": [box("0", "vagoneta", ON_SITE, .30), box("1", "draga", ON_SITE, .30),
                              box("2", "vagoneta", PARKED, .45)]}}
    result = evaluate(entries, images, {"min_confidence": {"vagoneta": .4}})
    labels = result["images"]["a"]["boxes"]
    assert [labels[k]["status"] for k in "012"] == ["low_confidence", "kept", "kept"]
    assert "0,40" in labels["0"]["reason"] and result["rules"]["min_confidence"] == {"vagoneta": .4}
    for bad in ({"min_confidence": {"vagoneta": 2}}, {"min_confidence": [.4]}, {"duplicates": {"containment": .1}}):
        with pytest.raises(ValueError):
            parse_config(bad)
