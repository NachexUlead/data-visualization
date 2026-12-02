"""Rotación de inferencia por cámara desde la configuración (fixtures sintéticos, no fotos de obra)."""
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from obra.analysis import camera_rotations, detect, image_rotation
from obra.inventory import scan
from test_pipeline import reviewed, workspace  # noqa: F401  (fixture)


def fake_model(monkeypatch):
    tensor = lambda value: SimpleNamespace(item=lambda: value)
    box = SimpleNamespace(xyxyn=[SimpleNamespace(tolist=lambda: [.1, .2, .7, .8])], cls=tensor(0), conf=tensor(.9))
    model = SimpleNamespace(task="detect", names={0: "test-class"}, predict=Mock(return_value=[SimpleNamespace(boxes=[box])]))
    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=lambda path: model, __version__="unit-fixture"))
    return model


def weights(tmp_path):
    path = tmp_path / "rotation-config.pt"
    path.write_bytes(b"unit fixture only")
    return path


def test_config_rotation_applies_to_every_camera(workspace, monkeypatch, tmp_path):  # noqa: F811
    _, c = workspace
    scan(c); sample = reviewed(c); fake_model(monkeypatch)
    c["camera_rotation"] = 180
    run = detect(c, weights(tmp_path))
    assert run["parameters"]["rotation"] == 180
    first = run["images"][sample["entries"][0]["id"]]
    assert first["boxes"][0]["box"] == pytest.approx([.3, .2, .9, .8])
    assert first["rotation"] == 180


def test_rotation_by_folder_keeps_each_camera_orientation(workspace, monkeypatch, tmp_path):  # noqa: F811
    _, c = workspace
    scan(c); sample = reviewed(c); model = fake_model(monkeypatch)
    c["camera_rotation"] = {"view-a": 180, "*": 0}
    run = detect(c, weights(tmp_path))
    assert run["parameters"]["rotation"] == "por-camara"
    assert run["parameters"]["rotation_by_camera"] == {"view-a": 180, "view-b": 0}
    by_folder = {e["folder_hint"]: run["images"][e["id"]] for e in sample["entries"]}
    assert by_folder["view-a"]["boxes"][0]["box"] == pytest.approx([.3, .2, .9, .8])
    assert by_folder["view-b"]["boxes"][0]["box"] == pytest.approx([.1, .2, .7, .8])
    # La copia idéntica en view-b no reutiliza la detección rotada de view-a.
    assert model.predict.call_count == 5
    assert image_rotation(run, next(e["id"] for e in sample["entries"] if e["folder_hint"] == "view-b")) == 0


def test_command_line_rotation_overrides_config_and_invalid_values_fail(workspace, monkeypatch, tmp_path):  # noqa: F811
    _, c = workspace
    scan(c); reviewed(c); fake_model(monkeypatch)
    c["camera_rotation"] = {"view-a": 180}
    assert detect(c, weights(tmp_path), rotation=0)["parameters"]["rotation"] == 0
    entries = [{"id": "x", "folder_hint": "view-a"}]
    for bad in (90, True, {"view-a": 45}):
        with pytest.raises(ValueError, match="camera_rotation"):
            camera_rotations({"camera_rotation": bad}, entries)
    with pytest.raises(ValueError, match="180"):
        camera_rotations({}, entries, override=90)


def test_old_runs_without_per_image_rotation_use_run_parameters():
    run = {"parameters": {"rotation": 180}, "images": {"a": {"boxes": []}}}
    assert image_rotation(run, "a") == 180
    assert image_rotation({"parameters": {"rotation": "por-camara"}, "images": {}}, "a") == 0
