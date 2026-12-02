"""Cámara movida contra la vista de referencia del tramo, con escenas sintéticas (no son fotos de obra)."""
import random
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from PIL import Image, ImageDraw, ImageFilter

from obra.daily_report import daily_report, report_csv, report_markdown
from obra.inventory import scan
from obra.periods import camera_key, periods, tramo_for
from obra.quality import assess, describe_view, invalid_ids, measure, moved_photos, thresholds, view_check
from obra.storage import read_json, settings, write_json

ZONE = ZoneInfo("America/Costa_Rica")
LATER = datetime(2026, 3, 1, 12, tzinfo=ZONE)


def scene(seed, size=(400, 300)):
    """Escena con textura en todo el cuadro, como una obra vista de lejos."""
    rng = random.Random(seed)
    w, h = size
    image = Image.new("RGB", (w // 8, h // 8))
    image.putdata([tuple(rng.randrange(60, 200) for _ in range(3)) for _ in range((w // 8) * (h // 8))])
    image = image.resize(size, Image.Resampling.NEAREST)
    draw = ImageDraw.Draw(image)
    for _ in range(40):
        x, y, s = rng.randrange(w), rng.randrange(h), rng.randrange(10, 60)
        draw.rectangle([x, y, x + s, y + s // 2], fill=tuple(rng.randrange(256) for _ in range(3)))
    return image


BIG = scene(1, (500, 375))
REFERENCE = BIG.crop((50, 37, 450, 337))


def shot(dx=0, dy=0, noise=0):
    image = BIG.crop((50 + dx, 37 + dy, 450 + dx, 337 + dy))
    if noise:
        rng = random.Random(noise)
        pixels = image.load()
        for _ in range(3000):
            pixels[rng.randrange(400), rng.randrange(300)] = tuple(rng.randrange(256) for _ in range(3))
        image = image.filter(ImageFilter.GaussianBlur(.8))
    return image


def ceiling():
    image = shot(noise=5)
    ImageDraw.Draw(image).rectangle([0, 0, 400, 210], fill=(205, 200, 196))
    return image


def edges(image):
    return measure(image)["edges"]


def test_view_check_tells_same_view_shift_other_scene_and_ceiling():
    limits = thresholds({})
    ref = edges(REFERENCE)
    same = view_check(ref, edges(shot(4, 2, noise=3)), limits)
    assert not same["moved"] and same["correlation"] > .5
    moved = view_check(ref, edges(shot(dx=60)), limits)
    assert moved["kind"] == "desplazada" and moved["shift"]["x_pct"] < 0  # La escena aparece corrida a la izquierda.
    assert "hacia la izquierda" in describe_view(moved)
    strict = thresholds({"quality_thresholds": {"max_reference_shift_pct": 10}})  # La escena sintética solo da para 12 % vertical.
    down = view_check(ref, edges(shot(dy=-37)), strict)
    assert down["kind"] == "desplazada" and down["shift"]["y_pct"] > 0
    other = view_check(ref, edges(scene(9)), limits)
    assert other["kind"] == "otra_escena" and other["correlation"] < .35
    roof = view_check(ref, edges(ceiling()), limits)
    assert roof["kind"] == "techo_o_alero" and roof["flat_gain"] >= .25
    assert describe_view(same) is None


def test_tramo_comes_from_camera_periods_and_daily_folders_are_one_camera():
    c = {"camera_periods": [
        {"name": "T0", "to": "2026-01-01T09:00:00", "usable": False},
        {"name": "T1", "from": "2026-01-01T09:00:01", "to": "2026-01-10T00:00:00", "reference": "cam/20260101/a.jpg"},
        {"name": "fija", "folder": "otra", "rotation": 0},
    ]}
    e = {"path": "cam/20260102/b.jpg", "folder_hint": "cam/20260102", "captured_at": "2026-01-02T10:00:00-06:00"}
    assert tramo_for(c, e)[0] == "T1" and tramo_for(c, e)[1]["reference"] == "cam/20260101/a.jpg"
    late = {**e, "captured_at": "2026-02-02T10:00:00-06:00"}
    assert tramo_for(c, late) == ("cam", None)
    assert tramo_for(c, {"folder_hint": "otra", "captured_at": None})[0] == "otra|fija"
    assert camera_key({"folder_hint": "imagenes_tratadas/2026-02-12"}) == "imagenes_tratadas"
    assert camera_key({"folder_hint": "20251006"}) == "." and camera_key({"folder_hint": "camA"}) == "camA"
    with pytest.raises(ValueError, match="reference"):
        periods({"camera_periods": [{"name": "x", "reference": ""}]})


def _site(tmp_path, extra=None):
    """Una cámara en carpetas diarias: días 1–3 bien, una foto al techo el día 2 y la cámara movida los días 4 y 5."""
    root = tmp_path / "source"
    photos = {}
    for day in (1, 2, 3):
        for hour in (8, 10, 12, 14):
            photos[f"cam/2026010{day}/2026010{day}_{hour:02d}0000.jpg"] = shot(noise=day * 100 + hour)
    photos["cam/20260102/20260102_110000.jpg"] = ceiling()
    for day in (4, 5):
        for hour in (8, 10, 12, 14):
            photos[f"cam/2026010{day}/2026010{day}_{hour:02d}0000.jpg"] = shot(dx=70, noise=day * 100 + hour)
    for path, image in photos.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        image.save(root / path, quality=92)
    config = tmp_path / "config.json"
    write_json(config, {"images_root": str(root), "output_dir": "results", "capture_timezone": "America/Costa_Rica",
                        **(extra or {})})
    c = settings(config, True)
    return c, scan(c)["entries"]


def test_assess_flags_ceiling_and_lasting_move_that_neighbors_accept(tmp_path):
    c, entries = _site(tmp_path)
    report = assess(c, entries)
    by_path = {i["path"]: i for i in report["images"].values()}
    assert report["references"]["cam"]["source"] == "automática"
    assert report["references"]["cam"]["path"].startswith(("cam/20260101", "cam/20260102", "cam/20260103"))
    roof = by_path["cam/20260102/20260102_110000.jpg"]
    assert "camara_movida" in roof["flags"] and roof["view_check"]["kind"] == "techo_o_alero"
    assert roof["reasons"] and "techo" in roof["reasons"][0]
    late = by_path["cam/20260105/20260105_120000.jpg"]
    # Las vecinas también están movidas, así que «encuadre» no salta; la referencia del tramo sí.
    assert "encuadre" not in late["flags"]
    assert late["flags"] == ["camara_movida"] and late["view_check"]["kind"] == "desplazada"
    good = [i for p, i in by_path.items() if p.startswith(("cam/20260101", "cam/20260103"))]
    assert good and all(not i["flags"] for i in good)
    assert report["summary"]["by_flag"]["camara_movida"] == 9
    assert report["summary"]["camera_moved_by_kind"] == {"otra_escena": 0, "desplazada": 8, "techo_o_alero": 1}
    (brk,) = report["suggested_breaks"]
    assert brk["photos"] == 8 and brk["first_path"] == "cam/20260104/20260104_080000.jpg"
    assert len(invalid_ids(c, entries)) == 9
    moved = moved_photos(c, entries)
    assert {m["kind"] for m in moved.values()} == {"techo_o_alero", "desplazada"}


def test_declared_period_and_reference_accept_the_new_view(tmp_path):
    c, entries = _site(tmp_path, {"camera_periods": [
        {"name": "V1", "to": "2026-01-03T23:59:59", "reference": "cam/20260101/20260101_100000.jpg"},
        {"name": "V2", "from": "2026-01-04T00:00:00"},
    ]})
    report = assess(c, entries)
    assert report["references"]["V1"]["source"] == "configurada"
    assert report["references"]["V1"]["path"] == "cam/20260101/20260101_100000.jpg"
    flagged = {i["path"] for i in report["images"].values() if "camara_movida" in i["flags"]}
    assert flagged == {"cam/20260102/20260102_110000.jpg"}
    assert report["suggested_breaks"] == [] and report["warnings"] == []
    # Una referencia que no existe avisa y cae en la automática.
    c["camera_periods"][0]["reference"] = "cam/no-existe.jpg"
    report = assess(c, entries)
    assert report["references"]["V1"]["source"] == "automática" and "no-existe" in report["warnings"][0]


def test_cached_measures_without_edge_map_are_measured_again(tmp_path):
    c, entries = _site(tmp_path)
    assess(c, entries)
    old = read_json(c["out"] / "quality.json")
    for image in old["images"].values():
        image.pop("edges", None)
    write_json(c["out"] / "quality.json", old)
    report = assess(c, entries)
    assert all(i.get("edges") for i in report["images"].values())


def test_daily_report_alerts_camera_moved(tmp_path):
    c, entries = _site(tmp_path)
    before = daily_report(c, now=LATER)
    assert before["parameters"]["quality_available"] is False
    assert "sin revisar; corre `obra quality`" in report_markdown([before])
    assess(c, entries)
    report = daily_report(c, now=LATER)
    days = {d["date"]: d for d in report["days"]}
    (roof,) = [a for a in days["2026-01-02"]["alerts"] if a["type"] == "camara_movida"]
    assert (roof["photos"], roof["of"], roof["from"]) == (1, 5, "11:00")
    assert "apunta al techo, alero o cielo" in roof["detail"] and "a las 11:00" in roof["detail"]
    (late,) = [a for a in days["2026-01-04"]["alerts"] if a["type"] == "camara_movida"]
    assert (late["photos"], late["of"], late["from"], late["to"]) == (4, 4, "08:00", "14:00")
    assert not [a for a in days["2026-01-03"]["alerts"] if a["type"] == "camara_movida"]
    assert report["summary"]["camera_moved_alerts"] == 3
    text = report_markdown([report])
    assert "Cámara movida" in text and "3 alertas" in text
    table = report_csv([report]).lstrip("﻿").splitlines()
    header = table[0].split(";")
    column = header.index("camara_movida")
    values = {row.split(";")[1]: row.split(";")[column] for row in table[1:]}
    assert values["2026-01-02"] == "sí" and values["2026-01-03"] == "no"
