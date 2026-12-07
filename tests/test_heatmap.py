"""Mapa de calor de uso del terreno con fotos sintéticas; nunca fotos del proyecto."""
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from obra.analysis import prepare_sample
from obra.api import create_app
from obra.heatmap import GRID_COLUMNS, heatmap_for, run_cli
from obra.inventory import scan
from obra.storage import read_json, settings, write_json

PHOTOS = ["20260101_080000", "20260101_120000", "20260102_100000", "20260103_100000", "20260104_230000",
          "patio/20260101_100000"]
LEFT, RIGHT, ROAD = [.0, .5, .25, .75], [.75, .5, 1.0, .75], [.4, .0, .6, .2]


def build(tmp_path, filters=None):
    root = tmp_path / "source" / "camara"
    (root / "patio").mkdir(parents=True)
    for i, name in enumerate(PHOTOS):
        Image.new("RGB", (64, 48), (40 + i * 30, 120, 60)).save(root / f"{name}.jpg")
    path = tmp_path / "config.json"
    config = {"images_root": str(root.parent), "output_dir": "results", "obra_name": "Obra de prueba"}
    if filters:
        config["detection_filters"] = filters
    write_json(path, config)
    c = settings(path, True)
    scan(c)
    sample = prepare_sample(c, 12)
    review_path = c["out"] / "reviews" / f"{sample['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["vagoneta", "draga"]
    write_json(review_path, review)
    ids = {e["path"].split("/", 1)[1][:-4]: e["id"] for e in sample["entries"]}

    def box(i, cls, where, score=.9):
        return {"id": str(i), "class": cls, "score": score, "box": where}

    images = {
        "20260101_080000": [box(0, "draga", LEFT), box(1, "draga", LEFT), box(2, "vagoneta", ROAD)],
        "20260101_120000": [box(0, "draga", LEFT)],
        "20260102_100000": [box(0, "draga", RIGHT), box(1, "draga", LEFT, .1)],
        "20260103_100000": [],
        "20260104_230000": [box(0, "vagoneta", ROAD)],
        "patio/20260101_100000": [box(0, "draga", RIGHT)],
    }
    run = {"signature": "fixture", "sample_id": sample["id"],
           "parameters": {"classes": ["draga", "vagoneta"], "confidence": .25, "weights_name": "fixture.pt"},
           "images": {ids[name]: {"boxes": boxes} for name, boxes in images.items()}}
    write_json(c["out"] / "run.json", run)
    return path, c, ids


def cell(value, x, y):
    grid = value["grid"]
    return grid["counts"][int(y * grid["rows"])][int(x * grid["columns"])]


def test_counts_each_photo_once_per_cell_and_skips_low_scores(tmp_path):
    path, c, ids = build(tmp_path)
    value = heatmap_for(settings(path), classes=["draga"])
    s = value["summary"]
    assert value["view"] == "" and value["view_label"] == "Todas las fotos"
    assert s["processed_photos"] == 6 and s["photos_with_machines"] == 4
    # Two overlapping dragas in one photo add 1, not 2; the 0.1 box is under the model threshold.
    assert cell(value, .1, .6) == 2
    assert cell(value, .9, .6) == 2
    assert cell(value, .5, .1) == 0  # vagonetas excluded
    assert s["peak_photos"] == 2 and s["peak_percent"] == pytest.approx(33.3)
    assert s["by_class"] == {"draga": {"photos": 4, "boxes": 5}}
    assert len(value["grid"]["counts"][0]) == GRID_COLUMNS


def test_date_range_and_both_classes(tmp_path):
    path, c, ids = build(tmp_path)
    value = heatmap_for(settings(path), "2026-01-02", "2026-01-04")
    assert value["classes"] == ["draga", "vagoneta"]
    assert value["summary"]["processed_photos"] == 3
    assert (value["summary"]["first_day"], value["summary"]["last_day"]) == ("2026-01-02", "2026-01-04")
    assert cell(value, .1, .6) == 0 and cell(value, .9, .6) == 1 and cell(value, .5, .1) == 1
    with pytest.raises(ValueError):
        heatmap_for(settings(path), "2026-01-05", "2026-01-01")
    with pytest.raises(ValueError):
        heatmap_for(settings(path), classes=["grua"])


def test_reference_photo_is_daytime_with_fewest_machines(tmp_path):
    path, c, ids = build(tmp_path)
    value = heatmap_for(settings(path))
    assert value["reference"]["id"] == ids["20260103_100000"]
    chosen = heatmap_for(settings(path), reference=ids["20260101_080000"])
    assert chosen["reference"]["machines"] == 3
    with pytest.raises(ValueError):
        heatmap_for(settings(path), reference="no-existe")


def test_views_from_filters_and_filtered_boxes_excluded(tmp_path):
    filters = {"views": [{"id": "patio", "description": "Patio", "path_glob": "camara/patio/*"},
                         {"id": "frente", "description": "Frente de obra", "zone": [[0, .3], [1, .3], [1, 1], [0, 1]]}]}
    path, c, ids = build(tmp_path, filters)
    value = heatmap_for(settings(path))
    assert value["view"] == "frente" and value["view_label"] == "Frente de obra"
    assert [v["id"] for v in value["views"]] == ["frente", "patio"]
    assert value["zone"] is not None
    # The road vagonetas fall outside the zone of the "frente" view.
    assert cell(value, .5, .1) == 0
    assert cell(heatmap_for(settings(path), include_filtered=True), .5, .1) == 2
    patio = heatmap_for(settings(path), view="patio")
    assert patio["summary"]["processed_photos"] == 1 and cell(patio, .9, .6) == 1
    with pytest.raises(ValueError):
        heatmap_for(settings(path), view="otra")


def test_api_json_and_png_under_both_routes(tmp_path):
    path, c, ids = build(tmp_path)
    client = TestClient(create_app(path, pilot_config=path))
    for base in ("/api", "/maquinaria/api"):
        value = client.get(base + "/heatmap", params={"classes": "draga"}).json()
        assert value["summary"]["peak_photos"] == 2 and "_reference_entry" not in value
        response = client.get(base + "/heatmap.png", params={"date_from": "2026-01-01", "date_to": "2026-01-02"})
        assert response.status_code == 200 and response.headers["content-type"] == "image/png"
        image = Image.open(BytesIO(response.content))
        assert image.width == 64 and image.height > 48  # photo plus legend band
    assert client.get("/api/heatmap", params={"date_from": "ayer"}).status_code == 409
    assert client.get("/api/heatmap.png", params={"rotation": 90}).status_code == 409


def test_png_rotation_turns_the_photo(tmp_path):
    path, c, ids = build(tmp_path)
    value = heatmap_for(settings(path), classes=["draga"])
    from obra.heatmap import render_png
    upright = Image.open(BytesIO(render_png(settings(path), value, 0))).convert("RGB")
    turned = Image.open(BytesIO(render_png(settings(path), value, 180))).convert("RGB")
    # The left-side hotspot moves to the right side when turned.
    assert upright.getpixel((4, 30)) != upright.getpixel((40, 6))
    assert turned.getpixel((59, 17)) == upright.getpixel((4, 30))


def test_cli_writes_png_and_json(tmp_path):
    path, c, ids = build(tmp_path)
    result = run_cli(settings(path), "2026-01-01", "2026-01-31", ["draga"], output=tmp_path / "salida")
    assert (tmp_path / "salida").is_dir()
    data = read_json(result["json"])
    assert data["summary"]["peak_photos"] == 2 and "grid" not in data
    assert Image.open(result["png"]).format == "PNG"
