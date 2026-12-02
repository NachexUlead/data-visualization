"""Obra sintética de dos semanas para el informe semanal; nunca fotos del proyecto.

Una cámara, una foto cada 30 min de 06:00 a 18:00, del lunes 5 al domingo 18 de enero
de 2026. Semana 2 (5–11 ene) más tranquila; semana 3 (12–18 ene) con:

- draga de lunes a viernes, de 07:00 a 16:00 (trabaja de mañana, parada después de las 12);
- dos vagonetas el martes y el jueves de 09:00 a 11:00;
- el miércoles 14 la cámara no manda fotos de 10:00 a 15:00 (cámara caída);
- fin de semana sin maquinaria.

Uso suelto (para la captura de ejemplo): ``python tests/weekly_report_fixture.py CARPETA``
crea la obra en CARPETA e imprime la ruta de su configuración.
"""
import sys
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageDraw

from obra.analysis import prepare_sample
from obra.inventory import scan
from obra.storage import read_json, settings, write_json
from obra.work_state import DEFAULTS as WORK_DEFAULTS
from obra.work_state import METHOD

FIRST = date(2026, 1, 5)
DRAGA = [.18, .42, .46, .78]
DRAGA_2 = [.58, .48, .80, .80]
VAGONETAS = [[.52, .30, .70, .50], [.70, .34, .88, .54]]


def _scene(size, moment_index):
    """Un dibujo sencillo de terreno para que el mapa de calor tenga fondo."""
    w, h = size
    image = Image.new("RGB", size, (150, 175, 205))
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, h * .32, w, h], fill=(150, 128, 98))
    draw.polygon([(0, h * .55), (w * .4, h * .45), (w, h * .6), (w, h), (0, h)], fill=(128, 108, 82))
    draw.rectangle([0, h * .9, w, h], fill=(95, 95, 95))
    draw.ellipse([w * .78, h * .05, w * .9, h * .18], fill=(240, 230, 190 - moment_index % 20))
    return image


def make(folder, *, work_state=True, size=(320, 240)):
    folder = Path(folder)
    root = folder / "fotos" / "camara-norte"
    root.mkdir(parents=True, exist_ok=True)
    names, boxes, states = [], {}, {}
    for offset in range(14):
        day = FIRST + timedelta(days=offset)
        for minute in range(6 * 60, 18 * 60, 30):
            hour = minute / 60
            if day == date(2026, 1, 14) and 10 <= hour < 15:
                continue  # cámara caída
            name = f"{day:%Y%m%d}_{minute // 60:02d}{minute % 60:02d}00.jpg"
            names.append(name)
            found, state = [], {}
            weekday = day.weekday()
            busy_week = offset >= 7
            if weekday < 5 and 7 <= hour < (16 if busy_week else 12):
                found.append({"id": "d0", "class": "draga", "score": .88, "box": DRAGA})
                state["d0"] = "trabajando" if hour < 12 else "parada"
                if busy_week and weekday == 0 and 13 <= hour < 15:
                    found.append({"id": "d1", "class": "draga", "score": .71, "box": DRAGA_2})
                    state["d1"] = "sin_dato"
            if busy_week and weekday in (1, 3) and 9 <= hour < 11:
                found += [{"id": f"v{i}", "class": "vagoneta", "score": .9, "box": b} for i, b in enumerate(VAGONETAS)]
            if not busy_week and weekday == 2 and 9 <= hour < 10:
                found.append({"id": "v0", "class": "vagoneta", "score": .9, "box": VAGONETAS[0]})
            boxes[name], states[name] = found, state
    for i, name in enumerate(names):
        path = root / name
        if not path.exists():
            _scene(size, i).save(path, quality=80)
    config = folder / "config.json"
    write_json(config, {"images_root": str(root.parent), "output_dir": "resultados",
                        "capture_timezone": "America/Costa_Rica",
                        "daily_report": {"obra_name": "Obra de ejemplo", "photo_interval_minutes": 30}})
    c = settings(config, True)
    scan(c)
    sample = prepare_sample(c, 20)
    review_path = c["out"] / "reviews" / f"{sample['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["vagoneta", "draga"]
    write_json(review_path, review)
    ids = {e["path"].split("/")[-1]: e["id"] for e in read_json(c["out"] / "inventory.json")["entries"]}
    run = {"signature": "ejemplo-semanal", "sample_id": sample["id"],
           "parameters": {"classes": ["draga", "vagoneta"], "confidence": .25, "weights_name": "ejemplo.pt"},
           "images": {ids[n]: {"boxes": boxes[n]} for n in names}}
    write_json(c["out"] / "run.json", run)
    if work_state:
        write_json(c["out"] / "work-state.json", {
            "method": METHOD, "signature": run["signature"], "sample_id": sample["id"],
            "generated_at": "2026-01-19T08:00:00-06:00", "parameters": WORK_DEFAULTS,
            "images": {ids[n]: {"boxes": {k: {"class": "draga", "state": v} for k, v in states[n].items()}}
                       for n in names if states[n]}})
    return config


if __name__ == "__main__":
    print(make(sys.argv[1], size=(960, 720)))
