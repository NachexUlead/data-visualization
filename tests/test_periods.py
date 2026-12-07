"""Periodos de cámara y horario diurno con fotos sintéticas (no son fotos de obra)."""
import pytest
from PIL import Image

from obra.analysis import camera_rotations, prepare_sample
from obra.inventory import scan
from obra.periods import period_flags, period_value, periods
from obra.quality import assess, invalid_ids
from obra.storage import settings, write_json

LIMONCITO = {
    "camera_periods": [
        {"name": "L0", "from": "2025-09-11T07:55:26", "to": "2025-09-17T19:19:26", "usable": False, "reason": "Pruebas en interiores"},
        {"name": "L1", "from": "2025-09-18T08:28:40", "to": "2025-11-06T13:13:23", "usable": False, "reason": "Sobreexpuesta"},
        {"name": "L2-empañada", "from": "2026-01-23T00:00:00", "to": "2026-02-11T11:54:04", "usable": False, "reason": "Lente empañada"},
        {"name": "L3-tratadas", "path_prefix": "imagenes_tratadas/", "from": "2026-02-11T12:24:18", "rotation": 0},
        {"name": "L3-crudas", "from": "2026-04-17T14:30:02", "rotation": 180},
    ],
    "daylight": ["05:30", "18:00"],
}


def entry(path, at, folder="cam"):
    return {"id": path, "path": path, "folder_hint": folder, "captured_at": at}


def test_periods_decide_usability_rotation_and_night():
    c = {"camera_rotation": 0, **LIMONCITO}
    l1 = entry("2025-10-01/a.jpg", "2025-10-01T10:00:00-06:00")
    assert period_flags(c, l1) == (["periodo_no_usable"], ["Sobreexpuesta"])
    fog = entry("2026-02-02/a.jpg", "2026-02-02T10:00:00-06:00")
    assert period_flags(c, fog)[0] == ["periodo_no_usable"]
    ok = entry("2025-12-01/a.jpg", "2025-12-01T10:00:00-06:00")
    assert period_flags(c, ok) == ([], [])
    assert period_flags(c, entry("x.jpg", "2025-12-01T05:29:59-06:00"))[0] == ["noche"]
    assert period_flags(c, entry("x.jpg", "2025-12-01T18:00:00-06:00"))[0] == ["noche"]
    # La misma fecha cambia de rotación según el origen: tratadas derechas, crudas invertidas.
    treated = entry("imagenes_tratadas/2026-04-16/IMG.jpg", "2026-04-16T10:00:00-06:00")
    raw = entry("2026-04-18/IMG_CAM_01.jpg", "2026-04-18T10:00:00-06:00")
    early_raw = entry("2026-04-17/IMG_CAM_01.jpg", "2026-04-17T14:00:00-06:00")
    assert period_value(c, treated, "rotation")[0] == 0
    assert period_value(c, raw, "rotation")[0] == 180
    assert camera_rotations(c, [treated, raw, early_raw]) == {treated["id"]: 0, raw["id"]: 180, early_raw["id"]: 0}
    assert camera_rotations(c, [raw], override=0) == {raw["id"]: 0}


def test_invalid_periods_are_rejected():
    for bad in ([{"from": "ayer"}], [{"rotation": 90}], [{"usable": "no"}], [{"color": "rojo"}], {"name": "x"}):
        with pytest.raises(ValueError):
            periods({"camera_periods": bad})
    with pytest.raises(ValueError, match="daylight"):
        period_flags({"daylight": ["mañana", "18:00"]}, entry("x.jpg", "2026-01-01T10:00:00-06:00"))


def test_sample_and_quality_skip_unusable_periods_and_night(tmp_path):
    root = tmp_path / "source" / "cam"
    root.mkdir(parents=True)
    names = ["20251001_100000", "20251201_100000", "20251201_230000", "20251202_100000"]
    for i, name in enumerate(names):
        Image.effect_noise((64, 48), 60 + i).convert("RGB").save(root / f"{name}.jpg")
    path = tmp_path / "config.json"
    write_json(path, {"images_root": str(root.parent), "output_dir": "results", "capture_timezone": "America/Costa_Rica",
                      **LIMONCITO})
    c = settings(path, True)
    inventory = scan(c)
    by_name = {e["path"].split("/")[-1][:-4]: e for e in inventory["entries"]}
    assert invalid_ids(c, inventory["entries"]) == {by_name["20251001_100000"]["id"], by_name["20251201_230000"]["id"]}
    report = assess(c, inventory["entries"])
    assert report["images"][by_name["20251001_100000"]["id"]]["flags"] == ["periodo_no_usable"]
    assert "brightness" not in report["images"][by_name["20251201_230000"]["id"]]
    sample = prepare_sample(c, 4)
    assert {e["path"].split("/")[-1][:-4] for e in sample["entries"]} == {"20251201_100000", "20251202_100000"}
