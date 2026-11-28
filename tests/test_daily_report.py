"""Synthetic fixtures for the daily site report; never project photographs."""
import json
import subprocess
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from obra.analysis import prepare_sample
from obra.api import create_app
from obra.daily_report import daily_report, report_csv, report_markdown
from obra.inventory import scan
from obra.storage import read_json, settings, write_json

ZONE = ZoneInfo("America/Costa_Rica")


def _times(day, start, end, step):
    minutes = range(start * 60, end * 60, step)
    return [f"{day}_{m // 60:02d}{m % 60:02d}00" for m in minutes]


CAMERAS = {
    # Day 1: works 06:00-09:30 and 14:00-17:30 (4.5 h hole). Day 2: nothing. Day 3: only 08:00-09:00.
    "camA": _times("20260101", 6, 10, 30) + _times("20260101", 14, 18, 30) + _times("20260103", 8, 10, 30)[:3],
    # Day 1: one photo per hour, no long hole.
    "camB": _times("20260101", 6, 18, 60),
}


def _make(tmp_path, extra=None):
    root = tmp_path / "source"
    for camera, names in CAMERAS.items():
        (root / camera).mkdir(parents=True)
        for name in names:
            Image.new("RGB", (8, 6), (10, 10, 10)).save(root / camera / f"{name}.jpg")
    path = tmp_path / "config.json"
    write_json(path, {"images_root": str(root), "output_dir": "results", "capture_timezone": "America/Costa_Rica",
                      "daily_report": {"obra_name": "Obra prueba", **(extra or {})}})
    c = settings(path, True)
    scan(c)
    sample = prepare_sample(c, 50)
    review_path = c["out"] / "reviews" / f"{sample['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["vagoneta", "draga"]
    write_json(review_path, review)
    ids = {e["path"]: e["id"] for e in read_json(c["out"] / "inventory.json")["entries"]}

    def box(cls):
        return {"id": cls, "class": cls, "score": .9, "box": [.1, .1, .5, .5]}

    boxes = {"camA/20260101_080000.jpg": [box("draga")], "camA/20260101_083000.jpg": [box("draga")],
             "camA/20260101_150000.jpg": [box("vagoneta"), box("vagoneta")]}
    skipped = "camA/20260103_090000.jpg"  # left without detection on purpose
    run = {"signature": "fixture", "sample_id": sample["id"],
           "parameters": {"classes": ["draga", "vagoneta"], "confidence": .25, "weights_name": "fixture.pt"},
           "images": {i: {"boxes": boxes.get(p, [])} for p, i in ids.items() if p != skipped}}
    write_json(c["out"] / "run.json", run)
    return path


@pytest.fixture
def obra(tmp_path):
    return _make(tmp_path)


LATER = datetime(2026, 2, 1, 12, tzinfo=ZONE)


def test_daily_summary_machines_photos_and_camera_alerts(obra):
    report = daily_report(settings(obra), now=LATER)
    assert report["obra"] == "Obra prueba"
    p = report["parameters"]
    # Median gap between consecutive photos of the same camera: 30 min -> 24 per camera in 12 h of light.
    assert (p["photo_interval_minutes"], p["expected_per_camera"], p["expected_source"]) == (30, 24, "estimado")
    assert p["cameras"] == ["camA", "camB"]
    day1, day2, day3 = report["days"]
    assert [d["date"] for d in report["days"]] == ["2026-01-01", "2026-01-02", "2026-01-03"]

    assert (day1["photos_received"], day1["daylight_photos"], day1["photos_expected"]) == (28, 28, 48)
    # 08:00 covers 07:45-08:00 (camB shot at 08:00 too), 08:30 covers 08:15-08:45.
    assert day1["machines"]["draga"]["approx_hours"] == pytest.approx(.75)
    assert day1["machines"]["vagoneta"]["max_simultaneous"] == 2
    down = [a for a in day1["alerts"] if a["type"] == "camara_caida"]
    assert down == [{"type": "camara_caida", "camera": "camA", "from": "09:30", "to": "14:00", "hours": 4.5,
                     "detail": "camA: sin fotos de 09:30 a 14:00 (4,5 h)."}]
    assert day1["longest_gap_hours"] == 4.5
    assert not [a for a in day1["alerts"] if a.get("camera") == "camB"]

    # A day with no photos at all still appears, with both cameras flagged.
    assert day2["photos_received"] == 0
    assert sorted(a["camera"] for a in day2["alerts"] if a["type"] == "sin_fotos") == ["camA", "camB"]
    assert day2["machines"]["draga"]["approx_hours"] == 0

    types = {a["type"] for a in day3["alerts"]}
    assert {"camara_caida", "sin_fotos", "pocas_fotos", "sin_procesar"} <= types
    late = next(a for a in day3["alerts"] if a["type"] == "camara_caida")
    assert (late["from"], late["to"]) == ("09:00", "18:00")

    s = report["summary"]
    assert (s["days"], s["days_with_alerts"], s["photos_received"], s["photos_expected"]) == (3, 3, 31, 144)
    assert s["max_vagonetas"] == 2 and s["draga_hours"] == pytest.approx(.75)


def test_threshold_interval_and_date_filters(tmp_path):
    path = _make(tmp_path, {"photo_interval_minutes": 60, "camera_down_hours": 5})
    report = daily_report(settings(path), "2026-01-01", "2026-01-01", now=LATER)
    assert len(report["days"]) == 1
    day = report["days"][0]
    assert day["photos_expected"] == 24 and day["coverage"] > 1
    assert not [a for a in day["alerts"] if a["type"] == "camara_caida"]  # 4.5 h < 5 h
    stricter = daily_report(settings(path), "2026-01-01", "2026-01-01", camera_down_hours=1, now=LATER)
    assert [a["camera"] for a in stricter["days"][0]["alerts"] if a["type"] == "camara_caida"] == ["camA"]
    with pytest.raises(ValueError):
        daily_report(settings(path), "2026-01-03", "2026-01-01")
    with pytest.raises(ValueError):
        daily_report(settings(path), "ayer")


def test_today_only_counts_elapsed_daylight(obra):
    noon = datetime(2026, 1, 3, 12, tzinfo=ZONE)
    report = daily_report(settings(obra), camera_down_hours=2, now=noon)
    today = report["days"][-1]
    assert today["partial_day"] is True
    assert today["photos_expected"] == 24  # 6 of 12 hours of light, two cameras
    late = next(a for a in today["alerts"] if a["type"] == "camara_caida")
    assert (late["from"], late["to"]) == ("09:00", "12:00")


def test_markdown_and_csv_are_shareable(obra):
    report = daily_report(settings(obra), now=LATER)
    md = report_markdown([report])
    assert md.startswith("# Resumen diario — Obra prueba")
    assert "| 2026-01-01 | 28 (28 / 48) | 0,75 | 2 | 4,5 h | Cámara caída |" in md
    assert "## Alertas" in md and "camA: sin fotos de 09:30 a 14:00" in md
    lines = report_csv([report]).lstrip("﻿").splitlines()
    assert lines[0].startswith("obra;fecha;dia_parcial;fotos_recibidas")
    assert lines[1].startswith("Obra prueba;2026-01-01;no;28;28;48;58;28;0,75;1;2;4,50;sí;")


def test_api_routes(obra):
    client = TestClient(create_app(obra))
    value = client.get("/api/daily-report", params={"date_from": "2026-01-01", "date_to": "2026-01-02"}).json()
    assert [d["date"] for d in value["days"]] == ["2026-01-01", "2026-01-02"]
    csv = client.get("/api/daily-report.csv")
    assert csv.status_code == 200 and "attachment" in csv.headers["content-disposition"]
    md = client.get("/api/daily-report.md", params={"camera_down_hours": 2})
    assert md.headers["content-type"].startswith("text/markdown") and "Más de 2,0 h".lower() in md.text.lower()
    assert client.get("/api/daily-report", params={"date_from": "x"}).status_code == 409
    assert client.get("/api/daily-report", params={"camera_down_hours": 0}).status_code == 409


def test_without_detection_or_photos_nothing_is_invented(tmp_path):
    path = tmp_path / "config.json"
    write_json(path, {"images_root": None, "output_dir": "output"})
    value = TestClient(create_app(path)).get("/api/daily-report").json()
    assert value["days"] == [] and value["detection_available"] is False
    assert "Sin detección activa" in report_markdown([value])


def test_cli_writes_one_file_pair_for_several_obras(tmp_path):
    first = _make(tmp_path / "a")
    second = _make(tmp_path / "b", {"obra_name": "Otra obra"})
    out = tmp_path / "informes"
    done = subprocess.run([sys.executable, "-m", "obra.cli", "daily-report", "--obra-config", str(first),
                           "--obra-config", str(second), "--date", "2026-01-01", "--output", str(out)],
                          capture_output=True, text=True, check=True)
    result = json.loads(done.stdout)
    assert result["obras"] == ["Obra prueba", "Otra obra"]
    assert any(a["type"] == "camara_caida" for a in result["alerts"])
    md = (out / "resumen-diario-2026-01-01.md").read_text(encoding="utf-8")
    assert md.count("# Resumen diario —") == 2
    rows = (out / "resumen-diario-2026-01-01.csv").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 3 and rows[2].startswith("Otra obra;2026-01-01")


def test_detection_filter_is_respected_like_the_timeline(tmp_path):
    # Every synthetic box is centred at (.3, .3); a zone covering only the lower half drops the vans.
    lower_half = [[0, .5], [1, .5], [1, 1], [0, 1]]
    path = _make(tmp_path)
    c = read_json(path)
    c["detection_filters"] = {"views": [{"id": "obra", "zone": lower_half, "zone_classes": ["vagoneta"]}]}
    write_json(path, c)
    run_path = settings(path)["out"] / "run.json"
    run = read_json(run_path)
    for image in run["images"].values():  # real runs give every box its own id
        for index, box in enumerate(image["boxes"]):
            box["id"] = str(index)
    write_json(run_path, run)
    report = daily_report(settings(path), now=LATER)
    assert report["summary"]["max_vagonetas"] == 0
    assert report["summary"]["draga_hours"] == pytest.approx(.75)  # the zone only applies to vans
    assert report["parameters"]["filters"]["removed"]["vagoneta"] == {"outside_zone": 2}
    md = report_markdown([report])
    assert "se descartaron 2 cajas en toda la corrida (vagoneta: 2 fuera de zona)" in md

    everything = daily_report(settings(path), now=LATER, include_filtered=True)
    assert everything["summary"]["max_vagonetas"] == 2
    assert "cuenta también lo filtrado" in report_markdown([everything])

    client = TestClient(create_app(path))
    assert client.get("/api/daily-report").json()["summary"]["max_vagonetas"] == 0
    assert client.get("/api/daily-report", params={"include_filtered": "true"}).json()["summary"]["max_vagonetas"] == 2
    done = subprocess.run([sys.executable, "-m", "obra.cli", "--config", str(path), "daily-report", "--include-filtered"],
                          capture_output=True, text=True, check=True)
    assert "| 2026-01-01 | 28 (28 / 48) | 0,75 | 2 |" in done.stdout
