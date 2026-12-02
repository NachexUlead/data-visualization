"""Servidor temporal para probar la página «Obras» en el navegador.

Fotos sintéticas de dos cámaras y un detector de mentira (marca una draga en cada foto, un
poco más lento para ver la barra de progreso). La obra se registra en disco antes de arrancar,
como las que ya existen: la página no crea obras. Nunca usa datos ni pesos del proyecto.
"""
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import uvicorn
from PIL import Image, ImageDraw

from obra.api import create_app
from obra.obras import Obras
from obras_helpers import register

ROOT = Path('/tmp/obra-obras-fixture')


def photos():
    for camera, flip in (('camara-norte', False), ('camara-sur', True)):
        folder = ROOT / 'fotos' / 'Puente Río Frío' / camera
        folder.mkdir(parents=True)
        for day in (10, 11, 12):
            for hour in (7, 9, 11, 13, 15):
                for minute in (0, 20, 40):
                    image = Image.new('RGB', (960, 720), (126, 150, 96))
                    draw = ImageDraw.Draw(image)
                    draw.rectangle((0, 0, 960, 250), fill=(150, 175, 200))
                    draw.rectangle((40, 270, 920, 300), fill=(90, 90, 95))
                    for k in range(0, 960, 60):  # árboles y postes: textura para el control de calidad
                        draw.rectangle((k, 200, k + 18, 330), fill=(30, 50, 25))
                        draw.rectangle((k + 25, 600, k + 40, 720), fill=(240, 240, 235))
                    x = 300 + hour * 10 + minute
                    draw.rectangle((x, 420, x + 170, 560), fill=(230, 180, 40))
                    draw.text((20, 680), f'{camera} 2026-03-{day} {hour:02d}:{minute:02d}', fill=(255, 255, 255))
                    if flip:
                        image = image.rotate(180)
                    image.save(folder / f'202603{day}_{hour:02d}{minute:02d}00.jpg', quality=80)


def fake_detector():
    box = SimpleNamespace(xyxyn=[Mock(tolist=lambda: [.35, .55, .55, .78])], cls=Mock(item=lambda: 1),
                          conf=Mock(item=lambda: .82))

    def predict(*args, **kwargs):
        time.sleep(.05)
        return [SimpleNamespace(boxes=[box])]
    model = SimpleNamespace(task='detect', names={0: 'dump_truck', 1: 'excavator'}, predict=predict)
    sys.modules['ultralytics'] = SimpleNamespace(YOLO=lambda _: model, __version__='fixture')


if __name__ == '__main__':
    shutil.rmtree(ROOT, ignore_errors=True)
    photos()
    models = ROOT / 'models'
    models.mkdir()
    (models / 'yolo26l_construction_v1.pt').write_bytes(b'pesos de prueba')
    fake_detector()
    obras = Obras(ROOT / 'data' / 'obras', models)
    register(obras, 'puente-rio-frio', 'Puente Río Frío', ROOT / 'fotos' / 'Puente Río Frío')
    uvicorn.run(create_app(ROOT / 'main.json', obras=obras), host='127.0.0.1', port=8000, log_level='warning')
