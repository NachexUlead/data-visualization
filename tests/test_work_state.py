"""Fotos sintéticas para el estado trabajando / parada; nunca fotos del proyecto."""
import random
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageEnhance

from obra.activity import activity_csv, activity_for
from obra.analysis import prepare_sample
from obra.api import create_app
from obra.daily_report import daily_report, report_csv, report_markdown
from obra.inventory import scan
from obra.storage import read_json, settings, write_json
from obra.work_state import compute, options, window_for

BOX = [.5, .4, .8, .8]
SIZE = (160, 120)


def _background(seed=7):
    rng = random.Random(seed)
    image = Image.new("RGB", SIZE)
    pixels = image.load()
    for x in range(SIZE[0]):
        for y in range(SIZE[1]):
            v = rng.randint(60, 200)
            pixels[x, y] = (v, v - 20, v - 40)
    return image


def _frame(angle=None, car=False, dark=False, brightness=1.0, seed=0):
    """Una "draga": bloque amarillo con un brazo. `angle` None = brazo fijo."""
    image = _background()
    draw = ImageDraw.Draw(image)
    x1, y1, x2, y2 = (int(BOX[0] * SIZE[0]), int(BOX[1] * SIZE[1]), int(BOX[2] * SIZE[0]), int(BOX[3] * SIZE[1]))
    draw.rectangle((x1 + 4, y1 + 20, x2 - 4, y2 - 2), fill=(230, 190, 20))
    draw.rectangle((x1 + 10, y1 + 24, x1 + 22, y1 + 34), fill=(20, 20, 20))
    import math
    a = math.radians(30 if angle is None else angle)
    cx, cy = x1 + 24, y1 + 22
    draw.line((cx, cy, cx + 44 * math.cos(a), cy - 44 * math.sin(a)), fill=(40, 30, 10), width=12)
    if car:
        draw.rectangle((x1 - 6, y2 - 22, x1 + 30, y2 - 4), fill=(30, 60, 200))
    rng = random.Random(seed)
    pixels = image.load()
    for _ in range(400):  # ruido leve de compresión
        x, y = rng.randrange(SIZE[0]), rng.randrange(SIZE[1])
        r, g, b = pixels[x, y]
        d = rng.randint(-6, 6)
        pixels[x, y] = (max(0, min(255, r + d)), max(0, min(255, g + d)), max(0, min(255, b + d)))
    if brightness != 1.0:
        image = ImageEnhance.Brightness(image).enhance(brightness)
    if dark:
        image = Image.new("RGB", SIZE, (5, 5, 5))
    return image


def _times(start_min, count, step):
    return [f"20260310_{(start_min + i * step) // 60:02d}{(start_min + i * step) % 60:02d}00" for i in range(count)]


SCENES = {
    # Brazo en otra posición en cada foto: trabajando.
    "trabaja": [dict(angle=(0, 60, 120, 170)[i % 4], seed=i) for i in range(7)],
    # Misma postura; un carro pasa por delante en una sola foto: sigue parada.
    "quieta": [dict(car=(i == 3), seed=i) for i in range(7)],
    # Misma postura; cambia la luz de toda la foto: parada, no trabajando.
    "luz": [dict(brightness=1.0 + .25 * (i % 2), seed=i) for i in range(5)],
    # Foto del medio negra.
    "oscura": [dict(dark=(i == 1), seed=i) for i in range(3)],
}


@pytest.fixture
def obra(tmp_path):
    root = tmp_path / "source"
    names = {}
    for camera, frames in SCENES.items():
        (root / camera).mkdir(parents=True)
        for name, spec in zip(_times(8 * 60, len(frames), 5), frames):
            _frame(**spec).save(root / camera / f"{name}.png")
            names.setdefault(camera, []).append(name)
    # Dos fotos con 3 h de diferencia: no hay con qué comparar.
    (root / "hueco").mkdir()
    for name in ("20260310_080000", "20260310_110000"):
        _frame(seed=1).save(root / "hueco" / f"{name}.png")
    path = tmp_path / "config.json"
    write_json(path, {"images_root": str(root), "output_dir": "results", "capture_timezone": "America/Costa_Rica",
                      "daily_report": {"obra_name": "Obra prueba"}})
    c = settings(path, True)
    scan(c)
    sample = prepare_sample(c, 50)
    review_path = c["out"] / "reviews" / f"{sample['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["vagoneta", "draga"]
    write_json(review_path, review)
    ids = {e["path"][:-4]: e["id"] for e in read_json(c["out"] / "inventory.json")["entries"]}
    with_draga = {f"trabaja/{n}" for n in names["trabaja"][1:6]} | {f"quieta/{n}" for n in names["quieta"][1:6]} \
        | {f"luz/{n}" for n in names["luz"][1:4]} | {f"oscura/{n}" for n in names["oscura"]} \
        | {"hueco/20260310_080000"}
    images = {}
    for key, image_id in ids.items():
        boxes = [{"id": "d1", "class": "draga", "score": .9, "box": BOX}] if key in with_draga else []
        if key == "trabaja/" + names["trabaja"][2]:
            boxes.append({"id": "v1", "class": "vagoneta", "score": .9, "box": [.0, .0, .2, .2]})
        images[image_id] = {"boxes": boxes}
    run = {"signature": "fixture", "sample_id": sample["id"],
           "parameters": {"classes": ["draga", "vagoneta"], "confidence": .25, "weights_name": "fixture.pt"},
           "images": images}
    write_json(c["out"] / "run.json", run)
    return path, c, ids, names


def _state(value, ids, key):
    return value["images"][ids[key]]["boxes"]["d1"]


def test_states_per_photo(obra):
    path, c, ids, names = obra
    value = compute(c)
    for name in names["trabaja"][1:6]:
        assert _state(value, ids, f"trabaja/{name}")["state"] == "trabajando", name
    for name in names["quieta"][1:6]:
        assert _state(value, ids, f"quieta/{name}")["state"] == "parada", name  # incluida la foto con el carro
    for name in names["luz"][1:4]:
        assert _state(value, ids, f"luz/{name}")["state"] == "parada", name
    dark = _state(value, ids, "oscura/" + names["oscura"][1])
    assert (dark["state"], dark["reason"]) == ("sin_dato", "foto_mala")
    # Sus vecinas siguen comparándose entre sí saltando la foto negra.
    assert _state(value, ids, "oscura/" + names["oscura"][0])["state"] == "parada"
    gap = _state(value, ids, "hueco/20260310_080000")
    assert (gap["state"], gap["reason"]) == ("sin_dato", "sin_vecinas")
    assert value["boxes"]["trabajando"] == 5 and value["boxes"]["sin_dato"] == 2
    assert value["auto_gap_minutes"]["trabaja"] == pytest.approx(12.5)
    assert "v1" not in value["images"][ids["trabaja/" + names["trabaja"][2]]]["boxes"]  # solo dragas


def test_window_respects_gap_and_size():
    from datetime import datetime, timedelta
    t0 = datetime(2026, 3, 10, 8)
    seq = [(t0 + timedelta(minutes=m), {"id": str(m)}) for m in (0, 5, 10, 40, 45)]
    before, after = window_for(seq, 2, 2, 12 * 60)
    assert [e["id"] for e in before] == ["0", "5"] and after == []
    before, after = window_for(seq, 3, 2, 12 * 60)
    assert before == [] and [e["id"] for e in after] == ["45"]


def test_options_are_validated(tmp_path):
    assert options({})["change_threshold"] == .08
    with pytest.raises(ValueError, match="traffic_runs"):
        options({"work_state": {"traffic_runs": "run.json"}})
    with pytest.raises(ValueError, match="use_zones"):
        options({"work_state": {"use_zones": "si"}})
    with pytest.raises(ValueError, match="change_threshold"):
        options({"work_state": {"change_threshold": 2}})
    with pytest.raises(ValueError, match="classes"):
        options({"work_state": {"classes": []}})


def test_activity_and_daily_report_split_hours(obra):
    path, c, ids, names = obra
    before = activity_for(c)
    assert before["work_state"]["available"] is False and "obra work-state" in before["work_state"]["note"]
    assert before["days"][0]["by_class"]["draga"]["work"] is None

    compute(c)
    value = TestClient(create_app(path)).get("/api/activity").json()
    assert value["work_state"]["available"] and value["work_state"]["classes"] == ["draga"]
    draga = value["days"][0]["by_class"]["draga"]
    hours = draga["work"]["hours"]
    # Las horas por estado suman las horas aproximadas con draga.
    assert sum(hours.values()) == pytest.approx(draga["approx_hours"], abs=.02)
    assert draga["work"]["photos"] == {"trabajando": 5, "parada": 10, "sin_dato": 2}
    assert hours["trabajando"] > 0 and hours["parada"] > 0
    assert value["days"][0]["by_class"]["vagoneta"]["work"] is None
    assert value["days"][0]["hour_states"][8] == {"draga": "trabajando"}
    assert value["summary"]["by_class"]["draga"]["work"]["photos"]["trabajando"] == 5

    csv_text = activity_csv(value)
    header, row = csv_text.lstrip("﻿").splitlines()[:2]
    assert header.endswith("draga_horas_trabajando;draga_horas_parada;draga_horas_sin_dato")
    assert row.split(";")[-3] == f"{hours['trabajando']:.2f}".replace(".", ",")

    report = daily_report(c, "2026-03-10", "2026-03-10")
    assert report["summary"]["draga_work_hours"]["trabajando"] == pytest.approx(hours["trabajando"])
    text = report_markdown([report])
    assert "Draga trabajando / parada / sin dato (h)" in text and "Draga trabajando / parada / sin dato:" in text
    table = report_csv([report]).lstrip("﻿").splitlines()
    assert table[0].endswith("horas_draga_trabajando;horas_draga_parada;horas_draga_sin_dato;camara_movida")


def test_stale_state_is_ignored(obra):
    path, c, ids, names = obra
    compute(c)
    run = read_json(c["out"] / "run.json")
    run["signature"] = "otra"
    write_json(c["out"] / "run.json", run)
    value = activity_for(c)
    assert value["work_state"]["available"] is False and "Desactualizado" in value["work_state"]["note"]
    report = report_markdown([daily_report(c, "2026-03-10", "2026-03-10")])
    assert "Draga trabajando o parada: Desactualizado" in report
    assert "Draga trabajando / parada / sin dato (h)" not in report


def test_cli_command(obra):
    path, c, ids, names = obra
    done = subprocess.run([sys.executable, "-m", "obra.cli", "--config", str(path), "work-state"],
                          capture_output=True, text=True, check=True)
    assert '"trabajando": 5' in done.stdout
    assert (c["out"] / "work-state.json").exists()
