"""Synthetic fixtures for the machinery activity timeline; never project photographs."""
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from obra.analysis import prepare_sample
from obra.api import create_app
from obra.inventory import scan
from obra.storage import read_json, settings, write_json

PHOTOS = ["20260101_080000", "20260101_083000", "20260101_090000", "20260101_120000",
          "20260102_100000", "20260103_070000", "sin-fecha"]


@pytest.fixture
def obra(tmp_path):
    root = tmp_path / "source" / "camara"
    root.mkdir(parents=True)
    for i, name in enumerate(PHOTOS):
        Image.new("RGB", (16, 12), (i * 30, 10, 10)).save(root / f"{name}.jpg")
    path = tmp_path / "config.json"
    write_json(path, {"images_root": str(root.parent), "output_dir": "results", "capture_timezone": "America/Costa_Rica"})
    c = settings(path, True)
    scan(c)
    sample = prepare_sample(c, 12)
    review_path = c["out"] / "reviews" / f"{sample['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["vagoneta", "draga"]
    write_json(review_path, review)
    by_name = {e["path"].split("/")[-1][:-4]: e["id"] for e in sample["entries"]}

    def box(cls, score=.9):
        return {"id": cls + str(score), "class": cls, "score": score, "box": [.1, .1, .5, .5]}

    images = {
        "20260101_080000": [box("draga")],
        "20260101_083000": [box("draga"), box("vagoneta"), box("vagoneta", .3)],
        "20260101_090000": [],
        "20260101_120000": [box("draga", .4)],
        "20260102_100000": [box("vagoneta")],
        "sin-fecha": [box("draga")],
    }  # 20260103_070000 stays unprocessed on purpose.
    run = {"signature": "fixture", "sample_id": sample["id"],
           "parameters": {"classes": ["draga", "vagoneta"], "confidence": .25, "weights_name": "fixture.pt"},
           "images": {by_name[name]: {"boxes": boxes} for name, boxes in images.items()}}
    write_json(c["out"] / "run.json", run)
    return path, by_name


def test_daily_activity_counts_hours_and_unprocessed_days(obra):
    path, ids = obra
    value = TestClient(create_app(path)).get("/api/activity").json()
    assert value["classes"] == ["draga", "vagoneta"]
    assert value["parameters"]["min_score"] == .25
    assert [d["date"] for d in value["days"]] == ["2026-01-01", "2026-01-02", "2026-01-03"]
    first, second, third = value["days"]
    assert (first["photos"], first["processed"]) == (4, 4)
    draga = first["by_class"]["draga"]
    assert draga["photos"] == 3 and draga["max_simultaneous"] == 1
    assert (draga["first_seen"], draga["last_seen"]) == ("08:00", "12:00")
    assert draga["first_photo_id"] == ids["20260101_080000"]
    # 08:00 covers to 08:15, 08:30 covers 08:15-08:45; 12:00 follows a 3 h gap capped at the 120 min
    # project gap, so it covers the hour before. The last photo of the day adds nothing after it.
    assert draga["approx_hours"] == pytest.approx(.75 + 1)
    assert value["parameters"]["gap_minutes"] == 120
    assert first["by_class"]["vagoneta"]["max_simultaneous"] == 2
    assert first["hours"][8] == {"draga": 1, "vagoneta": 2}
    assert first["hours"][9] == {"draga": 0, "vagoneta": 0}
    assert first["hours"][10] is None
    assert second["by_class"]["vagoneta"]["approx_hours"] == 0
    assert second["by_class"]["vagoneta"]["photos"] == 1
    assert (third["photos"], third["processed"]) == (1, 0)
    summary = value["summary"]
    assert summary["undated_photos"] == 1 and summary["unprocessed_photos"] == 1
    assert summary["by_class"]["draga"]["days"] == 1
    assert summary["by_class"]["vagoneta"] | {"approx_hours": 0} == {
        "days": 2, "photos": 2, "approx_hours": 0, "max_simultaneous": 2,
        "first_day": "2026-01-01", "last_day": "2026-01-02", "work": None}


def test_stricter_threshold_drops_weak_boxes_but_lower_cannot_recover(obra):
    path, _ = obra
    client = TestClient(create_app(path))
    strict = client.get("/api/activity", params={"min_score": .5}).json()
    day = strict["days"][0]
    assert day["by_class"]["draga"]["photos"] == 2
    assert day["by_class"]["vagoneta"]["max_simultaneous"] == 1
    assert client.get("/api/activity", params={"min_score": .1}).json()["parameters"]["min_score"] == .25
    assert client.get("/api/activity", params={"min_score": 2}).status_code == 409
    assert client.get("/api/activity", params={"gap_minutes": 0}).status_code == 409
    short = client.get("/api/activity", params={"gap_minutes": 60}).json()["days"][0]["by_class"]["draga"]
    assert short["approx_hours"] == pytest.approx(.75 + .5)


def test_activity_csv_export_for_spreadsheets(obra):
    path, _ = obra
    response = TestClient(create_app(path)).get("/api/activity.csv")
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    lines = response.text.lstrip("﻿").splitlines()
    assert lines[0].startswith("fecha;fotos;fotos_procesadas;draga_fotos")
    assert lines[1].startswith("2026-01-01;4;4;3;1;08:00;12:00;1,75")


def test_activity_without_detection_is_empty_not_invented(tmp_path):
    path = tmp_path / "config.json"
    write_json(path, {"images_root": None, "output_dir": "output"})
    value = TestClient(create_app(path)).get("/api/activity").json()
    assert value["detection_available"] is False and value["days"] == [] and value["classes"] == []
