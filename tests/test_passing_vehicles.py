"""Capa auxiliar «vehículo de paso» (YOLO11n COCO) separada de la maquinaria.

Fotos sintéticas y un YOLO falso: nunca fotos del proyecto ni pesos reales."""
import sys
import types

import pytest

from obra.analysis import prepare_sample
from obra.api import timeline_for
from obra.detection_filters import evaluate
from obra.inventory import scan
from obra.passing_vehicles import LAYER, detect, load, photos_for
from obra.storage import read_json, settings, write_json
from obra.work_state import box_state, compute, options

from test_work_state_traffic import BOX, CARS, Frames, car_box, frame

ZONE = [[0, 0], [1, 0], [1, .5], [0, .5]]           # la obra arriba; la calzada abajo
ROAD = [.10, .70, .30, .85]                           # caja en la calzada
SITE = [.10, .10, .30, .30]                           # caja dentro de la obra
FILTERS = {"views": [{"id": "v", "zone": ZONE, "zone_classes": ["vagoneta"]}]}


def _entries():
    return [{"id": "a", "captured_date": "2026-03-10", "captured_at": "2026-03-10T10:00:00-06:00", "path": "a.jpg"}]


def _vehicle(box, coco):
    return {"id": "v0", "class": LAYER, "coco_class": coco, "score": .8, "box": box}


def _label(box, vehicles, config=FILTERS):
    images = {"a": {"boxes": [{"id": "0", "class": "vagoneta", "score": .9, "box": box}]}}
    return evaluate(_entries(), images, config, vehicles)["images"]["a"]["boxes"]["0"]


# --- filtro de detecciones (0004) -------------------------------------------------------

def test_car_seen_as_vagoneta_is_a_passing_vehicle_even_inside_the_zone():
    label = _label(SITE, {"a": [_vehicle(SITE, "car")]})
    assert label["status"] == "passing_vehicle" and "carro" in label["reason"]


def test_truck_inside_the_zone_can_be_a_real_vagoneta():
    assert _label(SITE, {"a": [_vehicle(SITE, "truck")]})["status"] == "kept"


def test_truck_on_the_road_is_a_passing_vehicle_not_just_outside_zone():
    label = _label(ROAD, {"a": [_vehicle(ROAD, "truck")]})
    assert label["status"] == "passing_vehicle" and "calzada" in label["reason"]


def test_without_layer_or_when_disabled_nothing_changes():
    assert _label(ROAD, {})["status"] == "outside_zone"
    assert _label(ROAD, None)["status"] == "outside_zone"
    off = {**FILTERS, "passing_vehicles": False}
    assert _label(SITE, {"a": [_vehicle(SITE, "car")]}, off)["status"] == "kept"
    # Sin la capa, el resumen queda igual que antes (sin la llave nueva).
    images = {"a": {"boxes": [{"id": "0", "class": "vagoneta", "score": .9, "box": SITE}]}}
    assert "passing_vehicle" not in evaluate(_entries(), images, FILTERS)["summary"]["vagoneta"]


def test_little_overlap_is_not_enough():
    shifted = [SITE[0] + .15, SITE[1], SITE[2] + .15, SITE[3]]
    assert _label(SITE, {"a": [_vehicle(shifted, "car")]})["status"] == "kept"


def test_dragas_are_never_touched_by_the_vehicle_rule():
    images = {"a": {"boxes": [{"id": "0", "class": "draga", "score": .9, "box": SITE}]}}
    labels = evaluate(_entries(), images, FILTERS, {"a": [_vehicle(SITE, "truck")]})
    assert labels["images"]["a"]["boxes"]["0"]["status"] == "kept"


# --- trabajando / parada (0009) ---------------------------------------------------------

def _passing(i, x):
    return [{"id": f"paso:v{i}", "class": LAYER, "coco_class": "car", "score": .7, "box": car_box(x)}]


def test_passing_layer_masks_cars_in_front_of_a_quiet_machine():
    o = options({})
    images = {str(i): frame(car_x=x) for i, x in enumerate(CARS)}
    entries = [{"id": str(i)} for i in range(5)]
    blind = box_state(Frames(images), entries[2], entries[:2], entries[3:], BOX, o, {})
    assert blind["state"] == "trabajando"
    boxes = {str(i): _passing(i, x) for i, x in enumerate(CARS)}
    seen = box_state(Frames(images), entries[2], entries[:2], entries[3:], BOX, o, {"boxes": boxes})
    assert seen["state"] == "parada", seen


def test_passing_layer_counts_even_with_traffic_classes_set():
    o = options({"work_state": {"traffic_classes": ["vagoneta"]}})
    images = {str(i): frame(car_x=x) for i, x in enumerate(CARS)}
    entries = [{"id": str(i)} for i in range(5)]
    boxes = {str(i): _passing(i, x) for i, x in enumerate(CARS)}
    assert box_state(Frames(images), entries[2], entries[:2], entries[3:], BOX, o, {"boxes": boxes})["state"] == "parada"


def test_a_vehicle_box_that_never_moves_over_the_machine_is_not_masked():
    """YOLO11n puede ver la excavadora como «truck» en todas las fotos: esa caja no es un
    vehículo de paso y no debe tapar la máquina que trabaja."""
    o = options({})
    images = {str(i): frame(arm=(0, 70, 140, 30, 110)[i]) for i in range(5)}
    entries = [{"id": str(i)} for i in range(5)]
    on_machine = [{"id": "v0", "class": LAYER, "coco_class": "truck", "score": .5, "box": BOX}]
    boxes = {str(i): list(on_machine) for i in range(5)}
    value = box_state(Frames(images), entries[2], entries[:2], entries[3:], BOX, o, {"boxes": boxes})
    assert value["state"] == "trabajando", value
    assert value["traffic_photos"] == []


# --- comando y capa completa -------------------------------------------------------------

def _fake_ultralytics(monkeypatch, names, per_image):
    """Un YOLO falso: devuelve las cajas que `per_image` da para la imagen que recibe."""
    calls = []

    class T:
        def __init__(self, v):
            self.v = v

        def item(self):
            return self.v

        def tolist(self):
            return list(self.v)

    class Box:
        def __init__(self, cls, conf, xyxyn):
            self.cls, self.conf, self.xyxyn = T(cls), T(conf), [T(xyxyn)]

    class Result:
        def __init__(self, boxes):
            self.boxes = boxes

    class YOLO:
        task = "detect"

        def __init__(self, path):
            self.names = names

        def predict(self, image, classes, **kw):
            calls.append({"size": image.size, "classes": classes, **kw})
            boxes = per_image(image)
            return [Result([Box(c, s, b) for c, s, b in boxes if c in classes])]

    module = types.ModuleType("ultralytics")
    module.YOLO, module.__version__ = YOLO, "fake"
    monkeypatch.setitem(sys.modules, "ultralytics", module)
    return calls


COCO = {0: "person", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}


def _collection(tmp_path, count=9, sample=3, filters=None):
    root = tmp_path / "source" / "cam"
    root.mkdir(parents=True)
    for i in range(count):
        frame(car_x=CARS[i % len(CARS)]).save(root / f"20260310_08{i * 5:02d}00.png")
    write_json(tmp_path / "config.json", {"images_root": str(tmp_path / "source"), "output_dir": "results",
                                          "capture_timezone": "America/Costa_Rica",
                                          **({"detection_filters": filters} if filters else {})})
    c = settings(tmp_path / "config.json", True)
    scan(c)
    value = prepare_sample(c, sample)
    review_path = c["out"] / "reviews" / f"{value['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["vagoneta", "draga"]
    write_json(review_path, review)
    images = {e["id"]: {"source_sha256": e["sha256"],
                        "boxes": [{"id": "d1", "class": "draga", "score": .9, "box": BOX}]} for e in value["entries"]}
    write_json(c["out"] / "run.json", {"signature": "f", "sample_id": value["id"],
                                       "parameters": {"classes": ["draga", "vagoneta"], "confidence": .25,
                                                      "rotation": 180},
                                       "images": images})
    return c, value


def test_scope_vecinas_adds_the_photos_work_state_compares(tmp_path):
    c, sample = _collection(tmp_path, count=9, sample=3)
    in_sample = {e["id"] for e in sample["entries"]}
    assert {e["id"] for e in photos_for(c, "muestra")} == in_sample
    vecinas = photos_for(c, "vecinas")
    assert in_sample < {e["id"] for e in vecinas}
    assert len(vecinas) == 5     # 3 de la muestra (las primeras) + 2 después de la última
    assert len(photos_for(c, "todo")) == 9
    with pytest.raises(ValueError):
        photos_for(c, "otra")


def test_command_writes_a_separate_layer_and_feeds_work_state(tmp_path, monkeypatch):
    c, sample = _collection(tmp_path, count=5, sample=5)
    entries = sorted(read_json(c["out"] / "inventory.json")["entries"], key=lambda e: e["path"])

    from PIL import Image
    pixels = [Image.open(c["root"] / e["path"]).convert("RGB").tobytes() for e in entries]

    def per_image(image):
        # La foto llega girada 180° (como la detección de maquinaria): se devuelven cajas en
        # esas coordenadas y la capa las tiene que guardar en las de la foto original.
        original = image.rotate(180).tobytes()
        i = next(k for k, raw in enumerate(pixels) if raw == original)
        x1, y1, x2, y2 = car_box(CARS[i])
        return [(2, .8, [1 - x2, 1 - y2, 1 - x1, 1 - y1]), (0, .9, [0, 0, .1, .1])]

    weights = tmp_path / "yolo11n.pt"
    weights.write_bytes(b"pesos de prueba")
    calls = _fake_ultralytics(monkeypatch, COCO, per_image)
    before = compute(c)
    middle = before["images"][entries[2]["id"]]["boxes"]["d1"]
    assert middle["state"] == "trabajando"          # sin la capa, los carros parecen trabajo
    result = detect(c, weights)
    assert result["photos"] == 5 and result["new"] == 5 and result["vehicles"] == {"car": 5}
    assert calls[0]["classes"] == [2, 3, 5, 7] and calls[0]["conf"] == .25
    layer = read_json(c["out"] / "passing-vehicles.json")
    assert layer["parameters"]["rotation"] == 180 and layer["layer"] == LAYER
    saved = layer["images"][entries[0]["id"]]["boxes"][0]
    assert saved["class"] == LAYER and saved["coco_class"] == "car"
    assert saved["box"] == pytest.approx(car_box(CARS[0]), abs=1e-4)
    # La corrida de maquinaria no se tocó.
    assert read_json(c["out"] / "run.json")["signature"] == "f"
    # Segunda vez: todo sale de la caché.
    assert detect(c, weights)["new"] == 0 and len(calls) == 5
    after = compute(c)
    assert after["images"][entries[2]["id"]]["boxes"]["d1"]["state"] == "parada"
    assert after["traffic_sources"][-1]["layer"] == LAYER
    # El visor recibe la capa aparte de las cajas de maquinaria.
    state = timeline_for(c)
    image = state["detection"]["images"][entries[0]["id"]]
    assert [b["class"] for b in image["boxes"]] == ["draga"]
    assert image["passing_vehicles"][0]["coco_class"] == "car"
    assert state["detection"]["filters"]["passing_vehicles_layer"]["photos"] == 5
    # Si una foto cambia, sus cajas viejas no se usan.
    boxes, info = load(c, [{**entries[0], "sha256": "otro"}])
    assert boxes == {} and info["photos"] == 0


def test_command_refuses_machinery_weights_and_missing_classes(tmp_path, monkeypatch):
    c, _ = _collection(tmp_path, count=3, sample=3)
    weights = tmp_path / "pesos.pt"
    weights.write_bytes(b"x")
    _fake_ultralytics(monkeypatch, {0: "vagoneta", 1: "draga", 2: "car", 3: "truck", 4: "bus", 5: "motorcycle"},
                      lambda image: [])
    with pytest.raises(ValueError, match="maquinaria"):
        detect(c, weights)
    _fake_ultralytics(monkeypatch, {0: "car"}, lambda image: [])
    with pytest.raises(ValueError, match="bus"):
        detect(c, weights)
    with pytest.raises(ValueError, match=".pt"):
        detect(c, tmp_path / "no-existe.pt")
