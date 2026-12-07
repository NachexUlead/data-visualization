"""Firma de color de las dragas: robusta a la luz, distingue pinturas distintas y no confirma identidad."""
import numpy as np
from PIL import Image

from obra.color_signature import SAME_MIN, describe, similarity, summary
from obra.inventory import scan
from obra.storage import read_json, settings, write_json
from test_pipeline import reviewed

YELLOW, BLACK, ORANGE = (230, 180, 20), (30, 30, 30), (225, 110, 20)


def scene(body, tracks, cab=None, cast=(1, 1, 1), bright=1.0, shift=0, seed=0):
    """Escena sintética: cielo, tierra y una «draga» de dos bloques (superestructura y orugas)."""
    rng = np.random.default_rng(seed)
    img = np.zeros((360, 640, 3))
    img[:120] = (150, 180, 210)
    img[120:] = (120, 100, 70)
    img += rng.normal(0, 8, img.shape)
    x0 = 200 + shift
    img[150:260, x0:x0 + 180] = body
    img[260:300, x0 - 10:x0 + 200] = tracks
    if cab:
        img[110:170, x0 + 20:x0 + 80] = cab
    img = np.clip(img * np.asarray(cast) * bright, 0, 255).astype("uint8")
    return Image.fromarray(img), [(x0 - 10) / 640, 110 / 360, (x0 + 200) / 640, 300 / 360]


def test_same_paint_survives_light_and_camera_changes():
    yellow = describe(*scene(YELLOW, BLACK))
    warm_dim = describe(*scene(YELLOW, BLACK, cast=(1.15, 1.0, .8), bright=.7, shift=60, seed=1))
    result = similarity(yellow, warm_dim)
    assert result["score"] >= SAME_MIN and result["verdict"] == "same"


def test_different_paint_is_told_apart():
    yellow = describe(*scene(YELLOW, BLACK))
    black_yellow_cab = describe(*scene(BLACK, BLACK, cab=YELLOW, seed=2))
    orange = describe(*scene(ORANGE, BLACK, seed=3))
    assert similarity(yellow, black_yellow_cab)["verdict"] == "different"
    assert similarity(yellow, orange)["verdict"] == "different"


def test_palette_names_the_machine_colors_and_ignores_most_background():
    palette = summary(describe(*scene(YELLOW, BLACK)))
    names = [p["name"] for p in palette]
    assert names[:2] == ["amarillo", "negro"]
    assert sum(p["share"] for p in palette if p["name"] in ("amarillo", "negro")) > .85


def test_upside_down_camera_keeps_zones_in_machine_coordinates():
    image, box = scene(BLACK, YELLOW)  # orugas amarillas, cuerpo negro: las zonas se distinguen
    flipped = image.rotate(180)
    x1, y1, x2, y2 = box
    upright = describe(image, box)
    rotated = describe(flipped, [1 - x2, 1 - y2, 1 - x1, 1 - y1], rotation=180)
    assert similarity(upright, rotated)["zones"] > .97


def test_rejects_other_methods_and_empty_signatures():
    sig = describe(*scene(YELLOW, BLACK))
    assert similarity(sig, None) is None
    assert similarity(sig, {**sig, "method": "otro"}) is None


def color_workspace(tmp_path):
    root = tmp_path / "source" / "view-a"
    root.mkdir(parents=True)
    photos = {"20260101_080000.jpg": scene(YELLOW, BLACK),
              "20260101_120000.jpg": scene(YELLOW, BLACK, cast=(1.1, 1.0, .85), bright=.8, shift=40, seed=1),
              "20260101_150000.jpg": scene(BLACK, BLACK, cab=YELLOW, seed=2),
              "20260101_170000.jpg": scene(ORANGE, BLACK, seed=3)}
    boxes = {}
    for name, (image, box) in photos.items():
        image.save(root / name, quality=95)
        boxes[f"view-a/{name}"] = box
    path = tmp_path / "config.json"
    write_json(path, {"images_root": str(tmp_path / "source"), "output_dir": "results",
                      "capture_timezone": "America/Costa_Rica", "gap_minutes": 120})
    c = settings(path, True)
    scan(c)
    sample = reviewed(c)
    review_path = c["out"] / "reviews" / f"{sample['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["draga"]
    write_json(review_path, review)
    context = {"sample_id": sample["id"], "signature": "color-fixture"}
    write_json(c["out"] / "run.json", {**context, "parameters": {"classes": ["draga"]}, "images": {
        e["id"]: {"source_sha256": e["sha256"], "boxes": [{"id": "0", "class": "draga", "box": boxes[e["path"]]}]}
        for e in sample["entries"]}})
    return c, context, {e["path"].split("/")[-1]: e for e in sample["entries"]}


def test_search_by_color_builds_its_own_index_and_flags_contradictions(tmp_path):
    from obra.reid import similar_photos

    c, context, entries = color_workspace(tmp_path)
    query, same, black, orange = (entries[n] for n in ("20260101_080000.jpg", "20260101_120000.jpg",
                                                       "20260101_150000.jpg", "20260101_170000.jpg"))
    result = similar_photos(c, query["id"], "0", "color")
    assert (c["out"] / "reid-colors.json").exists()  # sin modelo: la firma se calcula sola
    assert result["order"] == "color" and result["method"] is None
    assert [p["name"] for p in result["query_palette"]][:2] == ["amarillo", "negro"]
    matches = result["matches"]
    assert matches[0]["image_id"] == same["id"] and matches[0]["color"]["verdict"] == "same"
    assert {m["image_id"]: m["color"]["verdict"] for m in matches[1:]} == {black["id"]: "different", orange["id"]: "different"}
    assert all(m["status"] == "similar" and m["unit_id"] is None for m in matches)

    # Un grupo revisado manda en el orden, pero si los colores no cuadran el visor lo advierte.
    write_json(c["out"] / "reid-review.json", {**context, "groups": [{
        "status": "probable", "evidence": "Fixture",
        "members": [{"image_id": e["id"], "detection_id": "0", "source_sha256": e["sha256"]} for e in (query, black)]}]})
    flagged = similar_photos(c, query["id"], "0", "mixto")["matches"][0]
    assert flagged["image_id"] == black["id"] and flagged["status"] == "probable" and flagged["warning"]


def test_mixed_order_and_color_evaluation_use_the_same_signal(tmp_path):
    from obra.reid import METHOD, similar_photos
    from obra.reid_eval import evaluate

    c, context, entries = color_workspace(tmp_path)
    query, same, black, orange = (entries[n] for n in ("20260101_080000.jpg", "20260101_120000.jpg",
                                                       "20260101_150000.jpg", "20260101_170000.jpg"))
    # La forma (DINOv2 simulado) prefiere la negra; el color la corrige en el orden mixto.
    vectors = {query["id"]: [1.0, 0.0], same["id"]: [.8, .6], black["id"]: [.95, .3122], orange["id"]: [0.0, 1.0]}
    write_json(c["out"] / "reid-index.json", {**context, "method": METHOD, "vectors": {k: {"0": v} for k, v in vectors.items()}})
    assert similar_photos(c, query["id"], "0", "forma")["matches"][0]["image_id"] == black["id"]
    assert similar_photos(c, query["id"], "0", "mixto")["matches"][0]["image_id"] == same["id"]

    def obs(entry, unit):
        return {"image_id": entry["id"], "detection_id": "0", "source_sha256": entry["sha256"],
                "unit_id": unit, "evidence": "Fixture de prueba", "camera": "view-a"}

    reference = {**context, "observations": [obs(query, "AMARILLA"), obs(same, "AMARILLA"),
                                             obs(black, "NEGRA"), obs(orange, "NARANJA")]}
    assert evaluate(c, reference, "color")["metrics"]["top1"] == 1.0
    assert evaluate(c, reference, "forma")["metrics"]["top1"] == 0.0
    report = evaluate(c, reference, "mixto")
    assert report["ranking"] == "color+shape" and report["metrics"]["top1"] == 1.0
    assert (c["out"] / "reid-evaluation-mixto.json").exists()
