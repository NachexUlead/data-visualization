"""Cola de revisión con modelos falsos y fotos sintéticas: no son fotografías del proyecto."""
import json
import random

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import obra.review_queue as rq
from obra.api import create_app
from obra.inventory import scan
from obra.storage import read_json, settings, write_json

# Qué ve cada modelo falso según la foto (marcada en el píxel (1,1)).
# A = "sitesense" (etiquetas en inglés), B = "obra-real" (clases del proyecto).
SCENES = {
    0: ([("excavator", .9, [.1, .1, .4, .4])], [("draga", .88, [.11, .1, .41, .4])]),       # acuerdo claro
    1: ([("excavator", .45, [.1, .1, .4, .4])], [("draga", .5, [.1, .1, .4, .4])]),         # dudosa
    2: ([("excavator", .8, [.5, .5, .8, .8])], [("retroexcavadora", .7, [.5, .5, .8, .8])]),  # clase distinta
    3: ([("crane", .7, [.2, .2, .6, .9])], []),                                              # solo SiteSense
    4: ([], []),                                                                             # vacía
}


def photo(path, marker, seed, dark=False):
    rng = random.Random(seed)
    image = Image.new("RGB", (64, 48))
    image.putdata([(v, v, v) for v in (rng.randint(5, 25) if dark else rng.randint(30, 225) for _ in range(64 * 48))])
    image.putpixel((1, 1), (marker * 10, 0, 0))
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG")


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "fotos"
    scenes = {}
    n = 0
    for camera in ("cam-a", "cam-b"):
        for day in range(1, 7):
            for hour in (8, 10, 12, 14):
                scene = (day + hour // 2 + (camera == "cam-b")) % 5
                name = f"{camera}/202601{day:02d}_{hour:02d}0000.png"
                photo(root / name, scene, n)
                scenes[name] = scene
                n += 1
    photo(root / "cam-a/20260107_120000.png", 1, 999, dark=True)
    config = tmp_path / "config.json"
    write_json(config, {"images_root": str(root), "output_dir": "resultados", "capture_timezone": "America/Costa_Rica",
                        "gap_minutes": 120})
    c = settings(config, True)
    scan(c)
    weights = tmp_path / "pesos"
    weights.mkdir()
    (weights / "sitesense.pt").write_bytes(b"a")
    (weights / "obra-real.pt").write_bytes(b"b")
    calls = {"sitesense.pt": 0, "obra-real.pt": 0}

    def fake_loader(path):
        def predict(image, confidence, imgsz):
            calls[path.name] += 1
            scene = image.getpixel((1, 1))[0] // 10
            boxes = SCENES[scene][0 if path.name == "sitesense.pt" else 1]
            return [b for b in boxes if b[1] >= confidence]
        return {}, predict

    monkeypatch.setattr(rq, "load_predictor", fake_loader)
    models = [f"sitesense={weights / 'sitesense.pt'}", f"obra-real={weights / 'obra-real.pt'}"]
    return c, config, models, calls, scenes


def test_lote_elige_fotos_informativas_y_respeta_exclusiones(workspace, tmp_path):
    c, _, models, calls, scenes = workspace
    frozen = tmp_path / "prueba.txt"
    frozen.write_text("cam-a/20260101_080000.png\ncam-a/20260101_100000.png  # dos fotos congeladas\n")
    labeled = tmp_path / "ya.json"
    write_json(labeled, {"images": [{"path": "cam-b/20260102_080000.png"}]})
    result = rq.create_batch(c, models, size=20, pool=48, frozen=[frozen], exclude=[labeled], log=lambda _: None)
    assert result["skipped"] == {"prueba_congelada": 2, "ya_etiquetada": 1, "foto_mala": 1}
    assert calls["sitesense.pt"] == 45  # 49 fotos - 3 excluidas - la oscura, que se salta sin correr modelos
    batch = rq.load_batch(c, result["batch"])
    paths = {i["path"] for i in batch["items"]}
    assert len(paths) == 20
    assert not paths & {"cam-a/20260101_080000.png", "cam-a/20260101_100000.png", "cam-b/20260102_080000.png",
                        "cam-a/20260107_120000.png"}
    # Las fotos con acuerdo claro no entran: solo dudas, desacuerdos, contradicciones y un par de vacías.
    reasons = [set(i["reasons"]) for i in batch["items"]]
    assert all(r for r in reasons)
    assert sum(r == {"vacia"} for r in reasons) == 2
    by_scene = {scenes[i["path"]] for i in batch["items"] if "vacia" not in i["reasons"]}
    assert {1, 2, 3} <= by_scene
    item = next(i for i in batch["items"] if scenes[i["path"]] == 2)
    assert item["prelabels"][0]["agreement"] == "clase distinta"
    assert item["prelabels"][0]["class"] == "draga"  # la de mayor confianza
    item = next(i for i in batch["items"] if scenes[i["path"]] == 3)
    assert item["prelabels"][0] == {**item["prelabels"][0], "class": "grúa", "agreement": "solo sitesense"}
    assert batch["summary"]["groups"] >= 10  # repartido entre cámaras y días
    assert batch["frozen_test"]["photos"] == 2

    # Las predicciones quedan en caché: un segundo lote no repite inferencias de las mismas fotos.
    before = dict(calls)
    second = rq.create_batch(c, models, size=10, pool=48, frozen=[frozen], exclude=[labeled], log=lambda _: None)
    assert calls == before
    assert not {i["path"] for i in rq.load_batch(c, second["batch"])["items"]} & paths


def test_aviso_de_disco_y_simulacion(workspace):
    c, _, models, calls, _ = workspace
    dry = rq.create_batch(c, models, size=20, dry_run=True, log=lambda _: None)
    assert dry["dry_run"] and "MB" in dry["disk"]["message"] and calls["sitesense.pt"] == 0
    with pytest.raises(ValueError, match="Libera espacio"):
        rq.create_batch(c, models, size=20, reserve_gb=10 ** 6, log=lambda _: None)


def test_guardar_revision_escribe_manifiesto(workspace, tmp_path):
    c, _, models, _, scenes = workspace
    batch = rq.load_batch(c, rq.create_batch(c, models, size=20, pool=48, log=lambda _: None)["batch"])
    disagree = next(i for i in batch["items"] if scenes[i["path"]] == 2)
    box = disagree["prelabels"][0]
    label = rq.save_label(c, batch["id"], disagree["image_id"], {
        "status": "accepted", "reviewer": "Prueba",
        "boxes": [{"class": "retroexcavadora", "box": box["box"], "origin": box["id"]},
                  {"class": "vagoneta", "box": [.0, .6, .2, .9]}]})
    assert label["status"] == "corrected"
    assert label["edits"] == {"accepted": 0, "reclassified": 1, "resized": 0, "deleted": 0, "added": 1}
    doubt = next(i for i in batch["items"] if scenes[i["path"]] == 1)
    rq.save_label(c, batch["id"], doubt["image_id"], {
        "status": "accepted", "reviewer": "Prueba",
        "boxes": [{"class": p["class"], "box": p["box"], "origin": p["id"]} for p in doubt["prelabels"]]})
    empty = next(i for i in batch["items"] if "vacia" in i["reasons"])
    rq.save_label(c, batch["id"], empty["image_id"], {"status": "empty", "reviewer": "Prueba", "boxes": []})
    bad = next(i for i in batch["items"] if scenes[i["path"]] == 3)
    rq.save_label(c, batch["id"], bad["image_id"], {"status": "bad_photo", "reviewer": "Prueba", "boxes": []})
    with pytest.raises(ValueError, match="vacía"):
        rq.save_label(c, batch["id"], bad["image_id"], {"status": "accepted", "reviewer": "Prueba", "boxes": []})
    with pytest.raises(ValueError, match="Clase"):
        rq.save_label(c, batch["id"], bad["image_id"], {"status": "accepted", "reviewer": "P",
                                                        "boxes": [{"class": "camión", "box": [0, 0, .5, .5]}]})

    manifest = read_json(c["out"] / "review-queue" / "manifest.json")
    assert manifest["classes"] == list(rq.CLASSES)
    assert manifest["summary"]["images"] == 3 and manifest["summary"]["bad_photo"] == 1
    record = next(r for r in manifest["images"] if r["path"] == disagree["path"])
    assert record["boxes_by_class"]["retroexcavadora"] == [box["box"]]
    assert record["boxes_by_class"]["vagoneta"] == [[0, .6, .2, .9]]
    assert {r["split"] for r in manifest["images"]} <= {"train", "val"}

    # Una foto que luego se congela para prueba sale del manifiesto de la cola.
    frozen = tmp_path / "prueba.txt"
    frozen.write_text(disagree["path"] + "\n")
    assert rq.build_manifest(c, frozen=[frozen])["summary"]["frozen_test"] == 1

    # El manifiesto de cinco clases se exporta a YOLO sin exigir partición test.
    from obra.detection_dataset import export_dataset
    for i, r in enumerate(manifest["images"]):
        r["split"] = "train" if i else "val"
    out = export_dataset(c, manifest, tmp_path / "dataset")
    assert out["classes"] == list(rq.CLASSES)
    yaml = (tmp_path / "dataset" / "data.yaml").read_text()
    assert "test:" not in yaml and "3: grúa" in yaml
    lines = {p.read_text() for p in (tmp_path / "dataset" / "labels").rglob("*.txt")}
    assert any(line.startswith("1 ") for text in lines for line in text.splitlines())  # retroexcavadora


def test_api_revision_rapida(workspace):
    c, config, models, _, _ = workspace
    batch_id = rq.create_batch(c, models, size=20, pool=48, log=lambda _: None)["batch"]
    client = TestClient(create_app(config))
    queue = client.get("/api/review-queue").json()
    assert queue["batches"][0]["id"] == batch_id and queue["batches"][0]["reviewed"] == 0
    assert queue["classes"] == list(rq.CLASSES)
    batch = client.get(f"/api/review-queue/{batch_id}").json()
    item = batch["items"][0]
    body = {"status": "accepted", "reviewer": "Visor",
            "boxes": [{"class": p["class"], "box": p["box"], "origin": p["id"]} for p in item["prelabels"]]}
    if not body["boxes"]:
        body["status"] = "empty"
    response = client.put(f"/api/review-queue/{batch_id}/items/{item['image_id']}", json=body)
    assert response.status_code == 200, response.text
    assert client.get(f"/api/review-queue/{batch_id}").json()["items"][0]["label"]["reviewer"] == "Visor"
    assert client.get("/api/review-queue").json()["totals"]["reviewed"] == 1
    manifest = client.get("/api/review-queue/manifest.json")
    assert manifest.status_code == 200 and json.loads(manifest.text)["summary"]["images"] == 1
    assert client.get("/api/review-queue/no-existe").status_code == 404
    bad = client.put(f"/api/review-queue/{batch_id}/items/{item['image_id']}",
                     json={**body, "status": "accepted", "boxes": [{"class": "draga", "box": [.5, .5, .4, .9]}]})
    assert bad.status_code == 409
    foreign = client.put(f"/api/review-queue/{batch_id}/items/{item['image_id']}", json=body,
                         headers={"origin": "http://evil.example"})
    assert foreign.status_code == 403


def test_grupos_de_vista_por_dhash():
    items = [{"id": "a", "folder_hint": "x", "captured_at": "1", "dhash": "0" * 16},
             {"id": "b", "folder_hint": "x", "captured_at": "2", "dhash": "000000000000000f"},
             {"id": "c", "folder_hint": "x", "captured_at": "3", "dhash": "f" * 16},
             {"id": "d", "folder_hint": "y", "captured_at": "1", "dhash": "0" * 16}]
    groups = rq.view_groups(items)
    assert groups["a"] == groups["b"] != groups["c"]
    assert groups["d"] != groups["a"]


def test_mapa_de_clases_configurable(workspace):
    c = {**workspace[0], "review_queue": {"class_map": {"Telescopic Handler": "manipulador", "car": None}}}
    mapping = rq.class_map(c)
    assert mapping["telescopic_handler"] == "manipulador" and mapping["car"] is None
    assert mapping["grua"] == "grúa"
    with pytest.raises(ValueError):
        rq.class_map({**c, "review_queue": {"class_map": {"x": "camión"}}})
