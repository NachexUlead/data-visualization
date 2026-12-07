"""Ephemeral fixture for the detection-filter browser test; never mounts the real data volume."""
import shutil
from pathlib import Path

import uvicorn
from PIL import Image, ImageDraw

from obra.analysis import prepare_sample
from obra.api import create_app
from obra.inventory import scan
from obra.storage import read_json, settings, write_json

SITE = [[0, .4], [1, .4], [1, 1], [0, 1]]

if __name__ == '__main__':
    root = Path('/tmp/obra-filters-fixture')
    shutil.rmtree(root, ignore_errors=True)
    photos = root / 'photos' / 'camara'
    photos.mkdir(parents=True)
    names = ('20260310-080000.jpg', '20260310-083000.jpg', '20260310-090000.jpg', '20260311-090000.jpg')
    for index, name in enumerate(names):
        image = Image.new('RGB', (320, 240), (150, 170, 120))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 320, 90), fill=(90, 90, 95))          # road at the top
        draw.rectangle((32, 14, 96, 70), fill=(230, 230, 230))       # van on the road
        draw.rectangle((128, 130, 192, 190), fill=(200, 160, 40))    # machine on site
        image.save(photos / name)
    path = root / 'config.json'
    write_json(path, {'images_root': str(photos.parent), 'output_dir': 'results',
                      'detection_filters': {'views': [{'id': 'calzada', 'description': 'Calzada con tráfico',
                                                       'zone': SITE, 'zone_classes': ['vagoneta']}],
                                            'isolated': {'classes': ['draga'], 'window_hours': 3}}})
    c = settings(path, True)
    inv = scan(c)
    sample = prepare_sample(c, 4)
    review_path = c['out'] / 'reviews' / f"{sample['id']}.json"
    review = read_json(review_path)
    review['target_classes'] = ['vagoneta', 'draga']
    write_json(review_path, review)
    van = {'id': '0', 'class': 'vagoneta', 'score': .81, 'box': [.1, .06, .3, .29]}
    machine = {'id': '1', 'class': 'draga', 'score': .77, 'box': [.4, .54, .6, .79]}
    boxes = [[van], [van, machine], [van], [machine]]
    images = {e['id']: {'processed_at': '2026-03-12T12:00:00+00:00', 'boxes': b} for e, b in zip(inv['entries'], boxes)}
    write_json(c['out'] / 'run.json', {
        'signature': 'synthetic-filters-fixture', 'sample_id': sample['id'],
        'parameters': {'classes': ['draga', 'vagoneta'], 'weights_name': 'synthetic-fixture-only', 'confidence': .25},
        'processed_at': '2026-03-12T12:00:00+00:00', 'images': images,
    })
    uvicorn.run(create_app(path), host='0.0.0.0', port=8000)
