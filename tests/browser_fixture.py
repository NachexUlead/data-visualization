"""Ephemeral timeline fixtures for browser tests; never mount the real data volume."""
from pathlib import Path

import uvicorn
from PIL import Image, ImageDraw

from obra.analysis import prepare_sample
from obra.api import create_app
from obra.inventory import scan
from obra.storage import read_json, settings, write_json

if __name__ == '__main__':
    root = Path('/tmp/obra-browser-fixture')
    photos = root / 'photos'
    photos.mkdir(parents=True, exist_ok=True)
    for index, name in enumerate(('20260101-120000.jpg', '20260101-120015.jpg', '20260102-120000.jpg', '20260102-120015.jpg')):
        image = Image.new('RGB', (320, 240), (210, 230, 245))
        ImageDraw.Draw(image).rectangle((32+index*12, 48, 128+index*12, 144), fill=(60, 90, 120))
        image.save(photos / name)
    path = root / 'config.json'
    write_json(path, {'images_root': str(photos), 'output_dir': 'results'})
    c = settings(path, True)
    inv = scan(c)
    sample = prepare_sample(c, 4)
    review_path = c['out'] / 'reviews' / f"{sample['id']}.json"
    review = read_json(review_path)
    review['target_class'] = 'car'
    write_json(review_path, review)
    images = {}
    for index, entry in enumerate(inv['entries']):
        if index == 2:
            continue  # Explicitly unprocessed, distinct from a processed empty image.
        images[entry['id']] = {
            'processed_at': '2026-01-05T12:00:00+00:00',
            'boxes': [] if index == 1 else [{'id':'0', 'class':'car', 'score':.9, 'box':[.1,.2,.4,.6]}],
        }
    write_json(c['out'] / 'run.json', {
        'signature':'synthetic-browser-fixture', 'sample_id':sample['id'],
        'parameters':{'class':'car', 'weights_name':'synthetic-fixture-only', 'rotation':180, 'confidence':.35},
        'processed_at':'2026-01-05T12:00:00+00:00', 'images':images,
    })
    uvicorn.run(create_app(path), host='0.0.0.0', port=8000)
