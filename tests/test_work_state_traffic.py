"""Tráfico delante de la draga: vehículos detectados, zona de obra y cambio fuera de la silueta.

Fotos sintéticas: una draga quieta y carros que pasan por dentro de su caja en casi todas las
fotos, como en la cámara de proeri con la calzada delante. Nunca fotos del proyecto."""
import random

import pytest
from PIL import Image, ImageDraw

from obra.analysis import prepare_sample
from obra.inventory import scan
from obra.storage import read_json, settings, write_json
from obra.work_state import box_state, compute, options

SIZE = (200, 150)
BOX = [.40, .40, .70, .80]          # la draga
PX = [int(BOX[0] * SIZE[0]), int(BOX[1] * SIZE[1]), int(BOX[2] * SIZE[0]), int(BOX[3] * SIZE[1])]


def _base(seed=3):
    rng = random.Random(seed)
    image = Image.new("RGB", SIZE)
    pixels = image.load()
    for x in range(SIZE[0]):
        for y in range(SIZE[1]):
            v = rng.randint(70, 190)
            pixels[x, y] = (v, v, v - 30)
    return image


def frame(car_x=None, car_w=30, car_y=None, car_h=16, arm=None, ring=None):
    """Draga quieta (bloque amarillo); `car_x` pinta un carro azul que pasa por delante;
    `arm` mueve el brazo; `ring` pinta algo que se mueve solo en el borde ampliado."""
    image = _base()
    d = ImageDraw.Draw(image)
    x1, y1, x2, y2 = PX
    d.rectangle((x1 + 3, y1 + 18, x2 - 3, y2 - 2), fill=(230, 190, 20))
    d.rectangle((x1 + 8, y1 + 22, x1 + 20, y1 + 32), fill=(20, 20, 20))
    import math
    a = math.radians(40 if arm is None else arm)
    d.line((x1 + 22, y1 + 20, x1 + 22 + 30 * math.cos(a), y1 + 20 - 30 * math.sin(a)), fill=(40, 30, 10), width=8)
    if car_x is not None:
        cy = y2 - car_h - 2 if car_y is None else car_y
        d.rectangle((car_x, cy, car_x + car_w, cy + car_h), fill=(30, 60, 210))
        d.rectangle((car_x + 4, cy + 3, car_x + car_w - 4, cy + 7), fill=(220, 230, 240))
    if ring is not None:
        # Algo que pasa al lado: sobre todo en el borde ampliado y apenas dentro de la caja.
        d.rectangle((x2 - 10, y1 + ring - 9, x2 + 9, y1 + ring + 40), fill=(250, 250, 250))
        d.rectangle((x1 - 9, y1 + 40 - ring, x1 + 7, y1 + 80 - ring), fill=(15, 15, 15))
    return image


def car_box(x, w=30, y=None, h=16):
    cy = PX[3] - h - 2 if y is None else y
    return [x / SIZE[0], cy / SIZE[1], (x + w) / SIZE[0], (cy + h) / SIZE[1]]


class Frames:
    def __init__(self, images):
        self.images = images

    def get(self, entry):
        image = self.images[entry["id"]].convert("L").resize((160, 120))
        return {"image": image, "size": SIZE, "bad": False}


# Un carro distinto por foto, siempre por dentro de la caja: la draga sigue quieta.
CARS = [72, 96, 120, 84, 108]


def _scene(boxes=True, **extra):
    images = {str(i): frame(car_x=x) for i, x in enumerate(CARS)}
    entries = [{"id": str(i)} for i in range(len(CARS))]
    detections = {str(i): [{"id": "v", "class": "vagoneta", "box": car_box(x)}] for i, x in enumerate(CARS)} if boxes else {}
    return Frames(images), entries, {"boxes": detections, **extra}


def test_static_machine_with_traffic_is_not_working():
    o = options({})
    frames, entries, context = _scene(boxes=False)
    blind = box_state(frames, entries[2], entries[:2], entries[3:], BOX, o, context)
    assert blind["state"] == "trabajando"      # sin cajas de vehículos, el tráfico parece trabajo
    frames, entries, context = _scene(boxes=True)
    seen = box_state(frames, entries[2], entries[:2], entries[3:], BOX, o, context)
    assert seen["state"] == "parada", seen     # con las cajas, los carros se tapan
    assert seen["traffic_photos"] == ["0", "1", "2", "3", "4"]
    assert all(p["masked"] for p in seen["pairs"])


def test_working_arm_survives_traffic_mask():
    o = options({})
    images = {str(i): frame(car_x=x, arm=(0, 70, 140, 30, 110)[i]) for i, x in enumerate(CARS)}
    entries = [{"id": str(i)} for i in range(5)]
    detections = {str(i): [{"id": "v", "class": "vagoneta", "box": car_box(x)}] for i, x in enumerate(CARS)}
    value = box_state(Frames(images), entries[2], entries[:2], entries[3:], BOX, o, {"boxes": detections})
    assert value["state"] == "trabajando", value


def test_vehicle_covering_the_machine_gives_no_data():
    o = options({})
    big = dict(car_x=PX[0] - 6, car_w=PX[2] - PX[0] + 12, car_y=PX[1] - 4, car_h=PX[3] - PX[1] + 8)
    covered = [0, 1, 3, 4]       # un camión tapa la draga en 4 de 5 fotos
    images = {str(i): frame(**big) if i in covered else frame() for i in range(5)}
    entries = [{"id": str(i)} for i in range(5)]
    box = car_box(big["car_x"], big["car_w"], big["car_y"], big["car_h"])
    detections = {str(i): [{"id": "v", "class": "vagoneta", "box": box}] for i in covered}
    value = box_state(Frames(images), entries[2], entries[:2], entries[3:], BOX, o, {"boxes": detections})
    assert (value["state"], value["reason"]) == ("sin_dato", "trafico")


def test_change_around_the_machine_is_no_data():
    o = options({})
    images = {str(i): frame(ring=(0, 30, 5, 35, 10)[i]) for i in range(5)}
    entries = [{"id": str(i)} for i in range(5)]
    value = box_state(Frames(images), entries[2], entries[:2], entries[3:], BOX, o, {})
    assert (value["state"], value["reason"]) == ("sin_dato", "cambio_fuera"), value
    assert value["outside_share"] >= .6


def test_zone_ignores_the_road():
    o = options({})
    frames, entries, context = _scene(boxes=False)
    # La calzada es la franja de abajo de la caja; la zona de obra termina justo encima.
    road_top = (PX[3] - 20) / SIZE[1]
    zone = [[0, 0], [1, 0], [1, road_top], [0, road_top]]
    value = box_state(frames, entries[2], entries[:2], entries[3:], BOX, o, {"zone": zone})
    assert value["state"] == "parada", value


def test_traffic_runs_from_another_collection(tmp_path):
    """Los carros del registro original (otra corrida, otra clase) se emparejan por SHA-256."""
    root = tmp_path / "source" / "cam"
    root.mkdir(parents=True)
    for i, x in enumerate(CARS):
        frame(car_x=x).save(root / f"20260310_08{i * 5:02d}00.png")
    write_json(tmp_path / "config.json", {"images_root": str(tmp_path / "source"), "output_dir": "results",
                                          "capture_timezone": "America/Costa_Rica",
                                          "work_state": {"traffic_runs": ["registro/run.json"]}})
    c = settings(tmp_path / "config.json", True)
    scan(c)
    sample = prepare_sample(c, 50)
    review_path = c["out"] / "reviews" / f"{sample['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["vagoneta", "draga"]
    write_json(review_path, review)
    entries = sorted(read_json(c["out"] / "inventory.json")["entries"], key=lambda e: e["path"])
    images = {e["id"]: {"boxes": [{"id": "d1", "class": "draga", "score": .9, "box": BOX}]} for e in entries}
    write_json(c["out"] / "run.json", {"signature": "f", "sample_id": sample["id"],
                                       "parameters": {"classes": ["draga", "vagoneta"], "confidence": .25},
                                       "images": images})
    with pytest.raises(ValueError, match="registro/run.json"):
        compute(c)
    cars = {f"x{i}": {"source_sha256": e["sha256"], "boxes": [{"id": "0", "class": "car", "box": car_box(x)}]}
            for i, (e, x) in enumerate(zip(entries, CARS))}
    write_json(c["out"] / "registro" / "run.json", {"signature": "carros", "images": cars})
    value = compute(c)
    middle = value["images"][entries[2]["id"]]["boxes"]["d1"]
    assert middle["state"] == "parada", middle
    assert value["traffic_sources"] == [{"run": "registro/run.json", "signature": "carros", "photos": 5}]
