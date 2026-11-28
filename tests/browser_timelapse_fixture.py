"""Ephemeral fixture for the timelapse browser test; synthetic photos only, never project data."""
import math
import shutil
from pathlib import Path

import uvicorn
from PIL import Image, ImageDraw

from obra.analysis import prepare_sample
from obra.api import create_app
from obra.inventory import scan
from obra.storage import read_json, settings, write_json
from obra.work_state import DEFAULTS, METHOD

SIZE = (1600, 1200)


def scene(step, night=False):
    """Terreno que se va excavando y una "draga" que se mueve; cielo oscuro de noche."""
    w, h = SIZE
    image = Image.new('RGB', SIZE, (30, 34, 40) if night else (126, 150, 96))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, w, 380), fill=(20, 24, 34) if night else (150, 178, 205))
    depth = 40 + step * 9
    draw.polygon([(200, h), (600, 520), (1000, 520), (1450, h)], fill=(70, 55, 40) if night else (165, 122, 80))
    draw.rectangle((640, 560, 960, 560 + depth), fill=(55, 45, 35) if night else (120, 85, 55))
    draw.rectangle((60, 420, 1540, 460), fill=(90, 90, 95))
    x = 380 + (step * 37) % 700
    draw.rectangle((x, 720, x + 260, 860), fill=(232, 186, 30))
    angle = math.radians(20 + (step * 25) % 60)
    draw.line((x + 60, 730, x + 60 + 220 * math.cos(angle), 730 - 220 * math.sin(angle)), fill=(50, 40, 20), width=30)
    return image, [x / w, 600 / h, (x + 270) / w, 870 / h]


if __name__ == '__main__':
    root = Path('/tmp/obra-timelapse-fixture')
    shutil.rmtree(root, ignore_errors=True)
    photos = root / 'photos' / 'camara'
    photos.mkdir(parents=True)
    names, boxes, states = [], {}, {}
    step = 0
    for day in range(1, 9):
        for hour in (6, 8, 10, 12, 14, 16, 22):
            name = f'202603{day:02d}_{hour:02d}0000.jpg'
            image, box = scene(step, night=hour == 22)
            image.save(photos / name, quality=85)
            names.append(name)
            if hour != 22:
                boxes[name] = [{'id': '0', 'class': 'draga', 'score': .82, 'box': box}]
                if hour in (10, 14):
                    boxes[name].append({'id': '1', 'class': 'vagoneta', 'score': .7, 'box': [.62, .62, .78, .74]})
                states[name] = 'trabajando' if step % 3 else 'parada'
            step += 1
    path = root / 'config.json'
    write_json(path, {'images_root': str(photos.parent), 'output_dir': 'results', 'obra_name': 'Obra sintética'})
    c = settings(path, True)
    inv = scan(c)
    sample = prepare_sample(c, 50)
    review_path = c['out'] / 'reviews' / f"{sample['id']}.json"
    review = read_json(review_path)
    review['target_classes'] = ['vagoneta', 'draga']
    write_json(review_path, review)
    by_name = {e['path'].split('/')[-1]: e['id'] for e in inv['entries']}
    images = {by_name[n]: {'processed_at': '2026-03-12T12:00:00+00:00', 'boxes': boxes.get(n, [])} for n in names}
    write_json(c['out'] / 'run.json', {
        'signature': 'synthetic-timelapse-fixture', 'sample_id': sample['id'],
        'parameters': {'classes': ['draga', 'vagoneta'], 'weights_name': 'synthetic-fixture-only', 'confidence': .25},
        'processed_at': '2026-03-12T12:00:00+00:00', 'images': images,
    })
    write_json(c['out'] / 'work-state.json', {
        'method': METHOD, 'signature': 'synthetic-timelapse-fixture', 'sample_id': sample['id'], 'parameters': dict(DEFAULTS),
        'boxes': {}, 'images': {by_name[n]: {'boxes': {'0': {'class': 'draga', 'state': s}}} for n, s in states.items()}})
    uvicorn.run(create_app(path), host='0.0.0.0', port=8000)
