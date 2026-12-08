"""Detalle marcado: se encuentra en la misma unidad, no en otra igual pintada igual, y la confirmación queda como evidencia."""
import numpy as np
from PIL import Image, ImageDraw

from obra.inventory import scan
from obra.storage import read_json, settings, write_json
from test_pipeline import reviewed

YELLOW, BLACK = (230, 180, 20), (30, 30, 30)


def machine(decal, shift=0, bright=1.0, seed=0):
    """Draga amarilla con orugas negras; ``decal`` dibuja la marca propia de la unidad."""
    rng = np.random.default_rng(seed)
    img = np.zeros((360, 640, 3))
    img[:120] = (150, 180, 210)
    img[120:] = (120, 100, 70)
    img += rng.normal(0, 6, img.shape)
    image = Image.fromarray(np.clip(img, 0, 255).astype("uint8"))
    draw = ImageDraw.Draw(image)
    x0 = 200 + shift
    draw.rectangle((x0, 150, x0 + 180, 260), fill=YELLOW)
    draw.rectangle((x0 - 10, 260, x0 + 200, 300), fill=BLACK)
    decal(draw, x0)
    arr = np.clip(np.asarray(image, dtype=np.float64) * bright, 0, 255).astype("uint8")
    return Image.fromarray(arr), [(x0 - 10) / 640, 150 / 360, (x0 + 200) / 640, 300 / 360]


def number_42(draw, x0):  # «número económico»: bloques negros con forma propia
    draw.rectangle((x0 + 110, 170, x0 + 116, 200), fill=BLACK)
    draw.rectangle((x0 + 110, 185, x0 + 128, 191), fill=BLACK)
    draw.rectangle((x0 + 124, 170, x0 + 130, 210), fill=BLACK)
    draw.rectangle((x0 + 138, 170, x0 + 158, 175), fill=BLACK)
    draw.rectangle((x0 + 152, 170, x0 + 158, 190), fill=BLACK)
    draw.rectangle((x0 + 138, 188, x0 + 158, 193), fill=BLACK)
    draw.rectangle((x0 + 138, 188, x0 + 144, 210), fill=BLACK)
    draw.rectangle((x0 + 138, 205, x0 + 158, 210), fill=BLACK)


def number_17(draw, x0):
    draw.rectangle((x0 + 116, 170, x0 + 122, 210), fill=BLACK)
    draw.rectangle((x0 + 138, 170, x0 + 158, 175), fill=BLACK)
    draw.polygon([(x0 + 152, 175), (x0 + 158, 175), (x0 + 146, 210), (x0 + 140, 210)], fill=BLACK)


def workspace(tmp_path):
    root = tmp_path / "source" / "cam1"
    root.mkdir(parents=True)
    photos = {"20260310_080000.jpg": machine(number_42),
              "20260312_090000.jpg": machine(number_42, shift=50, bright=.8, seed=1),
              "20260315_100000.jpg": machine(number_17, shift=20, seed=2)}
    for name, (image, _) in photos.items():
        image.save(root / name, quality=95)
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
    entries = {e["path"].split("/")[-1]: e for e in sample["entries"]}
    write_json(c["out"] / "run.json", {"sample_id": sample["id"], "signature": "detail-fixture",
                                       "parameters": {"classes": ["draga"]}, "images": {
        entries[n]["id"]: {"source_sha256": entries[n]["sha256"], "boxes": [{"id": "0", "class": "draga", "box": b}]}
        for n, (_, b) in photos.items()}})
    return c, entries


def detail_box():
    # El número ocupa x 110–158 y 170–210 dentro de la caja (x0-10 … x0+200, 150 … 300).
    return [(110 + 10 - 4) / 210, (170 - 150 - 4) / 150, (158 + 10 + 4) / 210, (210 - 150 + 4) / 150]


def test_marked_detail_is_found_only_on_the_same_unit(tmp_path):
    from obra.unit_detail import search

    c, e = workspace(tmp_path)
    query = e["20260310_080000.jpg"]
    result = search(c, query["id"], "0", detail_box(), "número 42 en la cabina")
    verdicts = {m["path"].split("/")[-1]: m["verdict"] for m in result["matches"]}
    assert verdicts == {"20260312_090000.jpg": "found", "20260315_100000.jpg": "not_found"}
    assert (c["out"] / "unit-details" / f"{query['id']}-0.json").exists()


def test_confirmation_becomes_confirmed_unit_in_search(tmp_path):
    from fastapi.testclient import TestClient

    from obra.api import create_app

    c, e = workspace(tmp_path)
    client = TestClient(create_app(tmp_path / "config.json"))
    query, same = e["20260310_080000.jpg"], e["20260312_090000.jpg"]
    crop = client.get(f"/api/images/{query['id']}/dragas/0/recorte")
    assert crop.status_code == 200 and crop.headers["content-type"] == "image/jpeg"
    assert client.post(f"/api/images/{query['id']}/dragas/0/detalle", json={"box": [.5, .5, .5, .6]}).status_code == 409
    assert client.post(f"/api/deteccion/images/{query['id']}/dragas/0/detalle", json={"box": detail_box()},
                       headers={"Origin": "https://example.invalid"}).status_code == 403
    found = client.post(f"/api/images/{query['id']}/dragas/0/detalle", json={"box": detail_box()}).json()
    assert found["matches"][0]["image_id"] == same["id"]
    response = client.post(f"/api/images/{query['id']}/dragas/0/confirmar", json={
        "members": [{"image_id": same["id"], "detection_id": "0"}], "unit_id": "DRAGA-42",
        "evidence": "Número 42 en la cabina, visto en las dos fotos"})
    assert response.status_code == 200 and response.json()["members"] == 2
    matches = client.get(f"/api/images/{query['id']}/dragas/0/similar?orden=color").json()["matches"]
    top = matches[0]
    assert (top["image_id"], top["status"], top["unit_id"]) == (same["id"], "confirmed", "DRAGA-42")
    assert all(m["status"] != "confirmed" for m in matches[1:])
