"""Ephemeral fixture for the heatmap browser test; synthetic photos only, never project data."""
import random
import shutil
from pathlib import Path

import uvicorn
from PIL import Image, ImageDraw

from obra.analysis import prepare_sample
from obra.api import create_app
from obra.inventory import scan
from obra.storage import read_json, settings, write_json

SITE = [[0, .35], [1, .35], [1, 1], [0, 1]]

if __name__ == '__main__':
    root = Path('/tmp/obra-heatmap-fixture')
    shutil.rmtree(root, ignore_errors=True)
    photos = root / 'photos' / 'camara'
    photos.mkdir(parents=True)
    rng = random.Random(7)
    names, boxes = [], []
    for day in range(1, 11):
        for hour in (7, 9, 11, 13, 15):
            name = f'202603{day:02d}-{hour:02d}0000.jpg'
            image = Image.new('RGB', (960, 720), (126, 150, 96))
            draw = ImageDraw.Draw(image)
            draw.rectangle((0, 0, 960, 250), fill=(150, 175, 200))      # sky
            draw.polygon([(120, 720), (380, 330), (620, 330), (900, 720)], fill=(160, 120, 80))  # dirt
            draw.rectangle((40, 270, 920, 300), fill=(90, 90, 95))       # road outside the zone
            image.save(photos / name)
            found = []
            if hour != 7:
                x = .42 + rng.uniform(-.05, .05)
                found.append({'id': '0', 'class': 'draga', 'score': .8, 'box': [x, .55, x + .18, .78]})
            if hour in (9, 13):
                x = .2 + rng.uniform(0, .5)
                found.append({'id': '1', 'class': 'vagoneta', 'score': .7, 'box': [x, .7, x + .16, .9]})
            if day % 3 == 0:
                found.append({'id': '2', 'class': 'vagoneta', 'score': .6, 'box': [.1, .36, .2, .42]})
            found.append({'id': '3', 'class': 'vagoneta', 'score': .9, 'box': [.6, .27, .72, .33]})  # road
            names.append(name)
            boxes.append(found)
    path = root / 'config.json'
    write_json(path, {'images_root': str(photos.parent), 'output_dir': 'results', 'obra_name': 'Obra sintética',
                      'detection_filters': {'views': [{'id': 'frente', 'description': 'Frente de obra', 'zone': SITE}]}})
    c = settings(path, True)
    inv = scan(c)
    sample = prepare_sample(c, 50)
    review_path = c['out'] / 'reviews' / f"{sample['id']}.json"
    review = read_json(review_path)
    review['target_classes'] = ['vagoneta', 'draga']
    write_json(review_path, review)
    by_name = {e['path'].split('/')[-1]: e['id'] for e in inv['entries']}
    images = {by_name[n]: {'processed_at': '2026-03-12T12:00:00+00:00', 'boxes': b} for n, b in zip(names, boxes)}
    write_json(c['out'] / 'run.json', {
        'signature': 'synthetic-heatmap-fixture', 'sample_id': sample['id'],
        'parameters': {'classes': ['draga', 'vagoneta'], 'weights_name': 'synthetic-fixture-only', 'confidence': .25},
        'processed_at': '2026-03-12T12:00:00+00:00', 'images': images,
    })
    uvicorn.run(create_app(path), host='0.0.0.0', port=8000)
