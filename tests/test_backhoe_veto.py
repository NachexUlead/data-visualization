"""Veto de retroexcavadoras: dragas de SiteSense que el modelo reentrenado ve como retroexcavadora.

Fotos sintéticas y un YOLO falso: nunca fotos del proyecto ni pesos reales."""
import json
import sys

import pytest

from obra.activity import activity_for
from obra.api import timeline_for
from obra.backhoe_veto import FILE, LAYER, detect, format_sweep, ground_truth, load, sweep
from obra.detection_filters import evaluate, parse_config
from obra.storage import read_json, settings, write_json

from test_passing_vehicles import _collection, _fake_ultralytics
from test_work_state_traffic import BOX

SITE = [.10, .10, .30, .30]
OTHER = [.60, .10, .85, .35]
ZONE = [[0, 0], [1, 0], [1, .5], [0, .5]]


def _entries():
    return [{"id": "a", "captured_date": "2026-03-10", "captured_at": "2026-03-10T10:00:00-06:00", "path": "a.jpg"}]


def _retro(box, score):
    return {"id": "r0", "class": LAYER, "label": "retroexcavadora", "score": score, "box": box}


def _label(box, backhoes, config=None, cls="draga"):
    images = {"a": {"boxes": [{"id": "0", "class": cls, "score": .8, "box": box}]}}
    config = {"backhoe_veto": {"min_confidence": .6}} if config is None else config
    return evaluate(_entries(), images, config, None, backhoes)["images"]["a"]["boxes"]["0"]


# --- regla del filtro -------------------------------------------------------------------

def test_draga_on_a_confident_backhoe_is_doubtful():
    label = _label(SITE, {"a": [_retro(SITE, .82)]})
    assert label["status"] == "backhoe_doubt"
    assert "retroexcavadora" in label["reason"] and "0,82" in label["reason"]
    assert label["backhoe"] == {"score": .82, "iou": 1.0}


def test_threshold_is_configurable():
    weak = {"a": [_retro(SITE, .55)]}
    assert _label(SITE, weak)["status"] == "kept"                                   # 0,55 < 0,6
    assert _label(SITE, weak, {"backhoe_veto": {"min_confidence": .5}})["status"] == "backhoe_doubt"
    assert _label(SITE, weak, {})["status"] == "backhoe_doubt"                      # provisional 0,5
    assert parse_config({})["backhoe"] == {"classes": {"draga"}, "iou": .5, "min_confidence": .5}


def test_little_overlap_is_not_a_veto():
    shifted = [SITE[0] + .12, SITE[1], SITE[2] + .12, SITE[3]]                       # IoU ≈ 0,25
    assert _label(SITE, {"a": [_retro(shifted, .9)]})["status"] == "kept"
    assert _label(SITE, {"a": [_retro(shifted, .9)]}, {"backhoe_veto": {"iou": .2}})["status"] == "backhoe_doubt"


def test_the_best_overlap_above_the_threshold_wins():
    backhoes = {"a": [_retro(SITE, .3), {**_retro([.11, .11, .31, .31], .9), "id": "r1"}]}
    label = _label(SITE, backhoes)
    assert label["status"] == "backhoe_doubt" and label["backhoe"]["score"] == .9


def test_without_layer_or_when_disabled_nothing_changes():
    assert _label(SITE, None)["status"] == "kept"
    assert _label(SITE, {})["status"] == "kept"
    assert _label(SITE, {"a": [_retro(SITE, .9)]}, {"backhoe_veto": False})["status"] == "kept"
    images = {"a": {"boxes": [{"id": "0", "class": "draga", "score": .8, "box": SITE}]}}
    assert "backhoe_doubt" not in evaluate(_entries(), images, {})["summary"]["draga"]
    assert evaluate(_entries(), images, {}, None, {"a": [_retro(SITE, .9)]})["summary"]["draga"]["backhoe_doubt"] == 1


def test_vagonetas_are_never_vetoed_by_default():
    assert _label(SITE, {"a": [_retro(SITE, .9)]}, cls="vagoneta")["status"] == "kept"


def test_outside_zone_keeps_its_reason():
    config = {"views": [{"id": "v", "zone": ZONE}], "backhoe_veto": {}}
    assert _label([.1, .7, .3, .9], {"a": [_retro([.1, .7, .3, .9], .9)]}, config)["status"] == "outside_zone"


def test_a_vetoed_draga_does_not_keep_a_neighbour_alive():
    """La regla de draga aislada solo mira lo que sobrevive: una draga dudosa en la foto vecina
    no cuenta como prueba de que hubo draga."""
    entries = [{"id": "a", "captured_date": "2026-03-10", "captured_at": "2026-03-10T10:00:00-06:00"},
               {"id": "b", "captured_date": "2026-03-10", "captured_at": "2026-03-10T10:30:00-06:00"}]
    images = {"a": {"boxes": [{"id": "0", "class": "draga", "score": .8, "box": SITE}]},
              "b": {"boxes": [{"id": "0", "class": "draga", "score": .8, "box": OTHER}]}}
    config = {"isolated": {"classes": ["draga"], "window_hours": 3}}
    labels = evaluate(entries, images, config, None, {"b": [_retro(OTHER, .9)]})["images"]
    assert labels["b"]["boxes"]["0"]["status"] == "backhoe_doubt"
    assert labels["a"]["boxes"]["0"]["status"] == "isolated"


@pytest.mark.parametrize("bad", [{"min_confidence": 0}, {"min_confidence": 1.5}, {"min_confidence": "0.5"},
                                 {"iou": 0}, {"classes": "draga"}])
def test_config_errors_are_explained(bad):
    with pytest.raises(ValueError, match="backhoe_veto"):
        parse_config({"backhoe_veto": bad})
    with pytest.raises(ValueError, match="backhoe_veto"):
        parse_config({"backhoe_veto": "sí"})


# --- capa: comando ----------------------------------------------------------------------

NAMES = {0: "draga", 1: "retroexcavadora", 2: "manipulador", 3: "grua", 4: "vagoneta"}


def test_command_writes_a_separate_layer_in_original_coordinates(tmp_path, monkeypatch):
    c, sample = _collection(tmp_path, count=3, sample=3)
    x1, y1, x2, y2 = BOX
    rotated = [1 - x2, 1 - y2, 1 - x1, 1 - y1]       # la foto llega girada 180°, como la detección
    calls = _fake_ultralytics(monkeypatch, NAMES, lambda image: [(1, .74, rotated), (0, .9, rotated)])
    weights = tmp_path / "obra-real.pt"
    weights.write_bytes(b"pesos de prueba")
    result = detect(c, weights)
    assert result["photos"] == 3 and result["new"] == 3 and result["retroexcavadoras"] == 3
    assert calls[0]["classes"] == [1] and calls[0]["conf"] == .10
    layer = read_json(c["out"] / FILE)
    saved = next(iter(layer["images"].values()))["boxes"][0]
    assert saved["class"] == LAYER and saved["score"] == .74
    assert saved["box"] == pytest.approx(BOX, abs=1e-4)
    assert read_json(c["out"] / "run.json")["signature"] == "f"           # la corrida no cambia
    assert detect(c, weights)["new"] == 0 and len(calls) == 3              # caché
    boxes, info = load(c)
    assert len(boxes) == 3 and info["confidence"] == .10
    entry = sample["entries"][0]
    assert load(c, [{**entry, "sha256": "otro"}])[0] == {}


def test_command_refuses_weights_without_backhoes(tmp_path, monkeypatch):
    c, _ = _collection(tmp_path, count=2, sample=2)
    weights = tmp_path / "sitesense.pt"
    weights.write_bytes(b"x")
    _fake_ultralytics(monkeypatch, {0: "vagoneta", 1: "draga"}, lambda image: [])
    with pytest.raises(ValueError, match="retroexcavadora"):
        detect(c, weights)
    with pytest.raises(ValueError, match=".pt"):
        detect(c, tmp_path / "no-existe.pt")
    # Un nombre inglés se reconoce por el mapa de clases de la cola de revisión.
    _fake_ultralytics(monkeypatch, {0: "excavator", 1: "backhoe_loader"}, lambda image: [])
    assert detect(c, weights)["retroexcavadoras"] == 0


# --- visor, línea de tiempo ---------------------------------------------------------------

def _with_layer(c, sample, scores):
    """Capa escrita a mano: una retroexcavadora encima de la draga de cada foto."""
    images = {e["id"]: {"source_sha256": e["sha256"], "boxes": [_retro(BOX, s)] if s else []}
              for e, s in zip(sample["entries"], scores)}
    write_json(c["out"] / FILE, {"layer": LAYER, "signature": "b", "parameters": {"confidence": .1}, "images": images})


def test_viewer_and_timeline_leave_out_doubtful_dragas(tmp_path):
    c, sample = _collection(tmp_path, count=3, sample=3, filters={"backhoe_veto": {"min_confidence": .7}})
    _with_layer(c, sample, [.9, .65, None])
    state = timeline_for(c)
    statuses = [state["detection"]["images"][e["id"]]["boxes"][0]["filter"]["status"] for e in sample["entries"]]
    assert statuses == ["backhoe_doubt", "kept", "kept"]
    filters = state["detection"]["filters"]
    assert filters["backhoe_layer"]["photos"] == 3 and filters["rules"]["backhoe_veto"]["min_confidence"] == .7
    assert filters["summary"]["draga"]["backhoe_doubt"] == 1
    clean = activity_for(c)
    assert clean["filters"]["removed"]["draga"] == {"backhoe_doubt": 1}
    assert sum(d["by_class"]["draga"]["photos"] for d in clean["days"]) == 2
    everything = activity_for(c, include_filtered=True)
    assert sum(d["by_class"]["draga"]["photos"] for d in everything["days"]) == 3


# --- medir el umbral ----------------------------------------------------------------------

def _scored(tmp_path):
    """Tres fotos anotadas. Foto 0: draga verdadera con una retro débil encima (0,35).
    Foto 1: falsa draga que es una retroexcavadora (0,75). Foto 2: draga verdadera sin retro."""
    c, sample = _collection(tmp_path, count=3, sample=3)
    entries = sample["entries"]
    for i, e in enumerate(entries):
        truth = {"draga": [BOX] if i != 1 else [], "retroexcavadora": [BOX] if i == 1 else []}
        write_json(c["out"] / "annotations" / f"{e['id']}.json",
                   {"source_key": e["sha256"], "boxes_by_class": truth, "complete": True})
    _with_layer(c, sample, [.35, .75, None])
    return c, sample


def test_sweep_shows_what_each_threshold_costs(tmp_path):
    c, _ = _scored(tmp_path)
    report = sweep(c, [.3, .5, .8])
    rows = {r["label"]: r for r in report["rows"]}
    assert report["photos"] == 3
    assert rows["sin veto"]["precision"] == pytest.approx(2 / 3, abs=1e-3) and rows["sin veto"]["recall"] == 1
    assert rows["0,3"]["vetoed"] == {"total": 2, "true_draga": 1, "false_draga": 1, "real_backhoe": 1}
    assert rows["0,3"]["recall"] == .5
    assert rows["0,5"]["precision"] == 1 and rows["0,5"]["recall"] == 1
    assert rows["0,5"]["vetoed"] == {"total": 1, "true_draga": 0, "false_draga": 1, "real_backhoe": 1}
    assert rows["0,8"]["vetoed"]["total"] == 0
    assert report["suggested"] == {"no_true_loss": .5, "best_f1": .5}
    text = format_sweep(report)
    assert "sin veto" in text and "0,5" in text


def test_sweep_reads_a_frozen_test_manifest(tmp_path):
    c, sample = _scored(tmp_path)
    for e in sample["entries"]:
        (c["out"] / "annotations" / f"{e['id']}.json").unlink()
    manifest = tmp_path / "prueba-congelada.json"
    images = [{"path": e["path"].replace("/", "\\"), "source_sha256": None, "complete": True,
               "boxes_by_class": {"draga": [BOX] if i != 1 else [], "retroexcavadora": []}}
              for i, e in enumerate(sample["entries"])]
    images.append({"path": "otra/obra.jpg", "complete": True, "boxes_by_class": {"draga": [BOX]}})
    write_json(manifest, {"classes": ["draga", "retroexcavadora"], "images": images})
    assert len(ground_truth(c, sample["entries"], manifest)) == 3
    report = sweep(c, [.5], manifest)
    assert report["photos"] == 3 and report["rows"][1]["precision"] == 1
    with pytest.raises(ValueError, match="anotación"):
        sweep(c, [.5])


def test_sweep_needs_the_layer_and_warns_below_its_floor(tmp_path):
    c, _ = _scored(tmp_path)
    assert sweep(c, [.05, .5])["warnings"]
    (c["out"] / FILE).unlink()
    with pytest.raises(ValueError, match="backhoe-layer"):
        sweep(c, [.5])


def test_cli_sweep_writes_the_report(tmp_path, monkeypatch, capsys):
    from obra.cli import main
    c, _ = _scored(tmp_path)
    monkeypatch.setattr(sys, "argv", ["obra", "--config", str(tmp_path / "config.json"), "backhoe-veto-sweep",
                                      "--threshold", ".5", "--threshold", ".8"])
    main()
    out = capsys.readouterr()
    assert json.loads(out.out)["suggested"]["no_true_loss"] == .5
    assert "umbral" in out.err
    assert len(read_json(c["out"] / "backhoe-veto-sweep.json")["rows"]) == 3


def test_filter_report_lists_vetoed_boxes(tmp_path):
    from obra.detection_filters import filter_report
    c, _ = _scored(tmp_path)
    config = read_json(tmp_path / "config.json")
    write_json(tmp_path / "config.json", {**config, "detection_filters": {"backhoe_veto": {"min_confidence": .5}}})
    report = filter_report(settings(tmp_path / "config.json", True))
    assert [r["status"] for r in report["removed"]] == ["backhoe_doubt"]
    assert report["removed"][0]["backhoe"]["score"] == .75
    assert report["before"]["draga"]["false_positives"] == 1 and report["after"]["draga"]["false_positives"] == 0
