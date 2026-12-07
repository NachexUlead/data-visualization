"""Filtro de fotos inválidas con imágenes sintéticas (no son fotos de obra)."""
import random

import pytest
from PIL import Image

from obra.analysis import prepare_sample
from obra.inventory import scan
from obra.quality import assess, flags_for, measure, thresholds, view_distances
from test_pipeline import workspace  # noqa: F401  (fixture)


def textured(seed, size=(160, 120)):
    rng = random.Random(seed)
    image = Image.new("RGB", size)
    image.putdata([(rng.randrange(40, 220),) * 3 for _ in range(size[0] * size[1])])
    return image


def test_measure_flags_dark_flat_and_overexposed_images():
    limits = thresholds({})
    good = measure(textured(1))
    assert flags_for(good, 0, limits) == []
    assert "oscura" in flags_for(measure(Image.new("RGB", (160, 120), (5, 5, 5))), 0, limits)
    flat = flags_for(measure(Image.new("RGB", (160, 120), (140, 140, 140))), 0, limits)
    assert "sin_contraste" in flat and "borrosa" in flat
    assert "sobreexpuesta" in flags_for(measure(Image.new("RGB", (160, 120), (250, 250, 250))), 0, limits)
    assert len(good["dhash"]) == 16


def test_isolated_view_change_is_flagged_but_a_lasting_one_is_not():
    a, b = "0" * 16, "f" * 16
    camera = [{"id": str(i), "folder_hint": "cam", "captured_at": f"2026-01-{i + 1:02d}", "dhash": a} for i in range(9)]
    camera[4]["dhash"] = b  # Una foto aislada con otro encuadre (cámara movida un momento).
    distances = view_distances(camera, 3)
    limits = thresholds({})
    assert flags_for({"brightness": 100, "contrast": 50, "sharpness": 30}, distances["4"], limits) == ["encuadre"]
    assert distances["3"] == 0
    lasting = [{**item, "dhash": b if i >= 4 else a} for i, item in enumerate(camera)]
    lasting_distances = view_distances(lasting, 3)
    assert lasting_distances["8"] == 0  # La nueva vista se acepta cuando se mantiene.
    assert view_distances([{"id": "x", "folder_hint": "solo", "captured_at": None, "dhash": a}], 3)["x"] is None


def test_thresholds_from_config_are_validated():
    assert thresholds({"quality_thresholds": {"min_contrast": 5}})["min_contrast"] == 5
    with pytest.raises(ValueError, match="quality_thresholds"):
        thresholds({"quality_thresholds": {"min_contrast": -1}})


def test_sample_skips_photos_marked_invalid(workspace):  # noqa: F811
    _, c = workspace
    root = c["root"]
    textured(7).save(root / "view-a" / "20260101_120000.jpg")
    textured(8).save(root / "view-a" / "20260101_150000.jpg")
    inventory = scan(c)
    report = assess(c, inventory["entries"])
    flat = {i["path"] for i in report["images"].values() if "sin_contraste" in i["flags"]}
    assert "view-a/20260101_120500.jpg" in flat and "view-a/20260101_150000.jpg" not in flat
    assert report["summary"]["invalid"] == len(flat)
    sample = prepare_sample(c, 5)
    assert not {e["path"] for e in sample["entries"]} & flat
    c["exclude_invalid_photos"] = False
    assert {e["path"] for e in prepare_sample(c, 5)["entries"]} & flat
