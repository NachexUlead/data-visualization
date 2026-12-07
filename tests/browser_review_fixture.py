"""Fixture efímera para la prueba de navegador de la revisión rápida; fotos sintéticas, nunca datos del proyecto."""
import random
import shutil
from pathlib import Path

import uvicorn
from PIL import Image, ImageDraw

import obra.review_queue as rq
from obra.api import create_app
from obra.inventory import scan
from obra.storage import settings, write_json

# Escena por foto (color de marca en el píxel (1,1)): qué ve cada modelo falso.
SCENES = {
    1: ([("excavator", .45, [.1, .45, .4, .8])], [("draga", .52, [.1, .46, .4, .8])]),
    2: ([("excavator", .8, [.5, .5, .8, .85])], [("retroexcavadora", .7, [.5, .5, .8, .85])]),
    3: ([("crane", .66, [.25, .2, .55, .9])], []),
    4: ([], []),
}

if __name__ == '__main__':
    root = Path('/tmp/obra-review-fixture')
    shutil.rmtree(root, ignore_errors=True)
    photos = root / 'photos'
    rng = random.Random(3)
    for camera in ('camara-norte', 'camara-sur'):
        for day in range(1, 5):
            for hour in (8, 11, 14):
                scene = 1 + (day + hour + (camera == 'camara-sur')) % 4
                image = Image.new('RGB', (960, 720), (126, 150, 96))
                draw = ImageDraw.Draw(image)
                draw.rectangle((0, 0, 960, 250), fill=(150, 175, 200))
                for _ in range(400):
                    x, y = rng.randint(0, 950), rng.randint(250, 710)
                    draw.rectangle((x, y, x + 8, y + 8), fill=(rng.randint(60, 200), rng.randint(60, 160), 70))
                for model in SCENES[scene]:
                    for _, _, (x1, y1, x2, y2) in model[:1]:
                        draw.rectangle((x1 * 960, y1 * 720, x2 * 960, y2 * 720), fill=(230, 180, 40))
                image.putpixel((1, 1), (scene * 10, 0, 0))
                path = photos / camera / f'202603{day:02d}_{hour:02d}0000.png'
                path.parent.mkdir(parents=True, exist_ok=True)
                image.save(path)
    config = root / 'config.json'
    write_json(config, {'images_root': str(photos), 'output_dir': 'results'})
    c = settings(config, True)
    scan(c)
    weights = root / 'pesos'
    weights.mkdir()
    (weights / 'sitesense.pt').write_bytes(b'a')
    (weights / 'obra-real.pt').write_bytes(b'b')

    def fake_loader(path):
        def predict(image, confidence, imgsz):
            boxes = SCENES[image.getpixel((1, 1))[0] // 10][0 if path.name == 'sitesense.pt' else 1]
            return [b for b in boxes if b[1] >= confidence]
        return {}, predict

    rq.load_predictor = fake_loader
    rq.create_batch(c, [f'sitesense={weights / "sitesense.pt"}', f'obra-real={weights / "obra-real.pt"}'],
                    size=12, pool=24, reserve_gb=0, log=print)
    uvicorn.run(create_app(config), host='0.0.0.0', port=8000)
