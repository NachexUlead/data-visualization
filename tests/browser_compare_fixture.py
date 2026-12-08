"""Ephemeral fixture for the compare-two-dates browser test; never mounts the real data volume.

Registro (/): two camera folders, no detection, so views come from the folder.
Maquinaria (?coleccion=maquinaria#comparar): two detection-filter views; «norte» is mounted upside down.
"""
import shutil
from pathlib import Path

import uvicorn
from PIL import Image, ImageDraw

from obra.analysis import prepare_sample
from obra.api import create_app
from obra.inventory import scan
from obra.storage import read_json, settings, write_json

DAYS = ('20260302', '20260316', '20260330')


def scene(day_index, upside_down):
    image = Image.new('RGB', (480, 320), (176, 206, 226))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 200, 480, 320), fill=(150, 128, 96))                     # terreno
    height = 30 + day_index * 45
    draw.rectangle((150, 200 - height, 330, 200), fill=(120, 130, 140))         # edificio que crece
    draw.rectangle((20, 230, 90, 280), fill=(220, 150, 30))                       # máquina
    draw.text((12, 12), f'dia {day_index + 1}', fill=(20, 40, 60))
    return image.rotate(180) if upside_down else image


def build(root, folders, filters):
    for folder, upside in folders.items():
        (root / 'photos' / folder).mkdir(parents=True)
        for i, day in enumerate(DAYS):
            for hour in ('080000', '140000'):
                scene(i, upside).save(root / 'photos' / folder / f'{day}-{hour}.jpg')
    config = {'images_root': str(root / 'photos'), 'output_dir': 'results'}
    if filters:
        config['detection_filters'] = filters
    path = root / 'config.json'
    write_json(path, config)
    return path


def detect(path):
    c = settings(path, True)
    inv = scan(c)
    sample = prepare_sample(c, len(inv['entries']))
    review_path = c['out'] / 'reviews' / f"{sample['id']}.json"
    review = read_json(review_path)
    review['target_classes'] = ['draga', 'vagoneta']
    write_json(review_path, review)
    machine = {'id': '0', 'class': 'draga', 'score': .8, 'box': [.04, .72, .19, .88]}
    images = {e['id']: {'processed_at': '2026-03-31T12:00:00+00:00',
                        'boxes': [dict(machine, box=[1 - .19, 1 - .88, 1 - .04, 1 - .72]) if e['path'].startswith('norte') else machine]}
              for e in inv['entries']}
    write_json(c['out'] / 'run.json', {
        'signature': 'synthetic-compare-fixture', 'sample_id': sample['id'],
        'parameters': {'classes': ['draga', 'vagoneta'], 'weights_name': 'synthetic-fixture-only', 'confidence': .25},
        'processed_at': '2026-03-31T12:00:00+00:00', 'images': images,
    })


if __name__ == '__main__':
    base = Path('/tmp/obra-compare-fixture')
    shutil.rmtree(base, ignore_errors=True)
    registro = build(base / 'registro', {'camara-a': False, 'camara-b': False}, None)
    settings(registro, True)
    scan(settings(registro, True))
    pilot = build(base / 'maquinaria', {'norte': True, 'sur': False}, {
        'views': [{'id': 'norte', 'description': 'Cámara norte (montada al revés)', 'path_glob': 'norte/*'},
                  {'id': 'sur', 'description': 'Cámara sur', 'path_glob': 'sur/*'}]})
    detect(pilot)
    uvicorn.run(create_app(registro, machinery_config=pilot), host='0.0.0.0', port=8000)
