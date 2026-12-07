"""«Obras»: obras ya registradas, análisis automático con avance, zonas y visor por obra.

Crear obras desde la página ya no existe: las pruebas registran la obra en disco (obras_helpers).

Las fotos son imágenes sintéticas creadas en la prueba y el detector es un doble; no se mide
la precisión de ningún modelo.
"""
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from obra.api import create_app
from obra.obras import Obras, class_mapping, thin
from obra.storage import read_json
from obras_helpers import register

ORIGIN = {"Origin": "http://127.0.0.1:8000"}


def photo(path, color=(120, 130, 90), exif_time=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (64, 48), color)
    # Un poco de textura para que el control de calidad no la marque como «sin contraste».
    for x in range(0, 64, 4):
        for y in range(48):
            image.putpixel((x, y), (20, 20, 20))
    for y in range(0, 48, 4):
        for x in range(64):
            image.putpixel((x, y), (230, 230, 230))
    if exif_time:
        exif = Image.Exif()
        exif[306] = exif_time
        image.save(path, exif=exif)
    else:
        image.save(path)


@pytest.fixture
def setup(tmp_path):
    fotos = tmp_path / "fotos"
    obra = fotos / "puente"
    # Colores distintos: cada foto tiene otro contenido (la detección se guarda por contenido).
    for minute in (0, 5, 20, 40):
        photo(obra / "camara-norte" / f"20260310_09{minute:02d}00.jpg", (100 + minute, 130, 90))
    for minute in (0, 30):
        photo(obra / "camara-sur" / f"20260310_10{minute:02d}00.jpg", (90, 100 + minute, 120))
    photo(obra / "camara-sur" / "IMG_0001.jpg", (80, 80, 160), exif_time="2026:03:10 11:00:00")
    (fotos / "otra").mkdir()
    models = tmp_path / "models"
    models.mkdir()
    (models / "yolo26l_construction_v1.pt").write_bytes(b"pesos de prueba")
    obras = Obras(tmp_path / "data" / "obras", models)
    client = TestClient(create_app(tmp_path / "main.json", obras=obras))
    return SimpleNamespace(tmp=tmp_path, fotos=fotos, folder=obra, models=models, obras=obras, client=client)


def fake_detector(monkeypatch, on_predict=None):
    box = SimpleNamespace(xyxyn=[Mock(tolist=lambda: [.2, .2, .5, .6])], cls=Mock(item=lambda: 1),
                          conf=Mock(item=lambda: .8))

    def predict(*args, **kwargs):
        if on_predict:
            on_predict()
        return [SimpleNamespace(boxes=[box])]
    model = SimpleNamespace(task="detect", names={0: "dump_truck", 1: "excavator", 2: "person"},
                            predict=Mock(side_effect=predict))
    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=lambda _: model, __version__="prueba"))
    return model


def create(s, name="Puente Río Frío", slug="puente-rio-frio"):
    return register(s.obras, slug, name, s.folder)


def test_obra_registrada_lee_la_carpeta_y_ordena_por_camara_y_fecha(setup):
    s = setup
    slug = create(s)
    assert slug == "puente-rio-frio"
    detail = s.client.get(f"/api/obras/{slug}").json()
    assert detail["trabajo"]["estado"] == "listo"
    assert detail["trabajo"]["pasos"][0]["nota"].startswith("7 fotos en 2 cámaras")
    cameras = {c["id"]: c for c in detail["camaras"]}
    assert set(cameras) == {"camara-norte", "camara-sur"}
    assert cameras["camara-sur"]["dated"] == 3  # la del nombre IMG_0001 trae la hora en el EXIF
    entries = read_json(s.obras.config(slug)["out"] / "inventory.json")["entries"]
    exif = next(e for e in entries if e["path"].endswith("IMG_0001.jpg"))
    assert exif["captured_at"].startswith("2026-03-10T11:00:00") and exif["capture_method"] == "exif_assumed_timezone"
    # Las fotos no se copian: la obra apunta a la carpeta original.
    assert not (s.obras.folder(slug) / "fotos").exists()
    listing = s.client.get("/api/obras").json()
    assert listing["obras"][0]["fotos"] == 7 and listing["detector"]["model"] == "yolo26l_construction_v1.pt"


def test_ya_no_se_crean_obras_desde_la_pagina(setup):
    s = setup
    slug = create(s)
    listing = s.client.get("/api/obras").json()
    assert set(listing) == {"obras", "detector"}
    assert s.client.get("/api/obras/carpetas", params={"ruta": str(s.fotos)}).status_code == 404
    assert s.client.get("/api/obras/revisar-carpeta", params={"ruta": str(s.folder)}).status_code == 404
    assert s.client.post("/api/obras/revisar-drive", headers=ORIGIN, json={"url": "https://drive.google.com/drive/folders/x"}).status_code in (404, 405)
    created = s.client.post("/api/obras", headers=ORIGIN, json={"nombre": "Otra", "origen": {"tipo": "carpeta", "ruta": str(s.folder)}})
    assert created.status_code in (404, 405)
    assert s.client.delete(f"/api/obras/{slug}", headers=ORIGIN).status_code in (404, 405)
    assert [o["slug"] for o in s.client.get("/api/obras").json()["obras"]] == [slug]
    assert s.obras.folder(slug).is_dir() and s.folder.is_dir()


def test_analizar_hace_todo_y_el_visor_de_la_obra_lo_muestra(setup, monkeypatch):
    s = setup
    slug = create(s)
    model = fake_detector(monkeypatch)
    r = s.client.put(f"/api/obras/{slug}", headers=ORIGIN, json={"cada_minutos": 0, "rotaciones": {"camara-sur": 180}})
    assert r.status_code == 200, r.text
    assert s.client.post(f"/api/obras/{slug}/analizar", headers=ORIGIN).status_code == 202
    assert s.obras.wait()
    job = s.client.get(f"/api/obras/{slug}").json()["trabajo"]
    assert job["estado"] == "listo", job
    states = {p["id"]: p["estado"] for p in job["pasos"]}
    assert states == {"calidad": "listo", "deteccion": "listo", "vehiculos": "omitido", "trabajo": "listo"}
    assert model.predict.call_count == 7
    c = s.obras.config(slug)
    run = read_json(c["out"] / "run.json")
    assert run["automatic"] and run["parameters"]["classes"] == ["draga", "vagoneta"]
    assert run["parameters"]["rotation"] == "por-camara"
    review = read_json(c["out"] / "reviews" / f"{run['sample_id']}.json")
    assert review["automatic"] and "Sin inspección humana" in review["selection_reason"]

    timeline = s.client.get(f"/obras/{slug}/api/timeline").json()
    assert timeline["obra_name"] == "Puente Río Frío"
    boxes = [b for image in timeline["detection"]["images"].values() for b in image["boxes"]]
    assert len(boxes) == 7 and {b["class"] for b in boxes} == {"draga"}
    assert s.client.get(f"/obras/{slug}/api/daily-report").status_code == 200
    assert s.client.get(f"/obras/{slug}/api/heatmap").status_code == 200
    assert s.client.get(f"/obras/{slug}/api/weekly-report.html").status_code == 200
    first = timeline["inventory"]["entries"][0]["id"]
    assert s.client.get(f"/obras/{slug}/api/images/{first}/preview").headers["content-type"] == "image/jpeg"
    assert s.client.get(f"/obras/{slug}", follow_redirects=False).status_code == 307
    assert s.client.get("/obras/no-existe/api/timeline").status_code == 404

    # Volver a analizar reutiliza lo ya detectado.
    s.client.post(f"/api/obras/{slug}/analizar", headers=ORIGIN)
    assert s.obras.wait()
    assert model.predict.call_count == 7


def test_una_foto_cada_x_minutos_por_camara(setup):
    items = [{"id": str(i), "path": f"a/{i}", "folder_hint": cam, "captured_at": f"2026-03-10T09:{m:02d}:00-06:00"}
             for i, (cam, m) in enumerate([("a", 0), ("a", 5), ("a", 20), ("b", 1), ("b", 2), ("a", 34)])]
    items.append({"id": "x", "path": "a/x", "folder_hint": "a", "captured_at": None})
    assert {e["id"] for e in thin(items, 15)} == {"0", "2", "3", "x"}
    assert len(thin(items, 0)) == 7


def test_cancelar_guarda_lo_hecho_y_luego_sigue(setup, monkeypatch):
    s = setup
    slug = create(s)
    s.client.put(f"/api/obras/{slug}", headers=ORIGIN, json={"cada_minutos": 0})
    calls = []

    def stop_after_two():
        calls.append(1)
        if len(calls) == 2:
            s.obras._cancel.set()
    model = fake_detector(monkeypatch, stop_after_two)
    s.client.post(f"/api/obras/{slug}/analizar", headers=ORIGIN)
    assert s.obras.wait()
    job = s.client.get(f"/api/obras/{slug}").json()["trabajo"]
    assert job["estado"] == "cancelado"
    assert "sigue donde quedó" in job["mensaje"]
    run = read_json(s.obras.config(slug)["out"] / "run.json")
    assert len(run["images"]) == 2

    model.predict.side_effect = lambda *a, **k: [SimpleNamespace(boxes=[])]
    model.predict.reset_mock()
    s.client.post(f"/api/obras/{slug}/analizar", headers=ORIGIN)
    assert s.obras.wait()
    assert model.predict.call_count == 5  # solo las que faltaban
    assert s.client.get(f"/api/obras/{slug}").json()["trabajo"]["estado"] == "listo"


def test_sin_detector_instalado_lo_dice_claro(setup, monkeypatch):
    s = setup
    slug = create(s)
    monkeypatch.setitem(sys.modules, "ultralytics", None)
    monkeypatch.setattr("obra.obras.importlib.util.find_spec", lambda name: None)
    s.client.post(f"/api/obras/{slug}/analizar", headers=ORIGIN)
    assert s.obras.wait()
    job = s.client.get(f"/api/obras/{slug}").json()["trabajo"]
    assert job["estado"] == "error" and "compose.detection.yaml" in job["mensaje"]
    assert [p["estado"] for p in job["pasos"]] == ["listo", "detenido", "pendiente", "pendiente"]


def test_un_analisis_a_la_vez_y_trabajo_interrumpido(setup, monkeypatch):
    s = setup
    slug = create(s)
    other = create(s, "Puente Río Frío", "puente-rio-frio-2")
    gate = threading.Event()
    fake_detector(monkeypatch, lambda: gate.wait(5))
    s.client.post(f"/api/obras/{slug}/analizar", headers=ORIGIN)
    busy = s.client.post(f"/api/obras/{other}/analizar", headers=ORIGIN)
    assert busy.status_code == 409 and "Ya hay un análisis en curso" in busy.json()["detail"]
    gate.set()
    assert s.obras.wait()
    # Un trabajo que quedó «corriendo» tras reiniciar el programa se muestra como interrumpido.
    path = s.obras.folder(other) / "trabajo.json"
    path.write_text(json.dumps({"estado": "corriendo", "pasos": []}), encoding="utf-8")
    assert s.client.get(f"/api/obras/{other}").json()["trabajo"]["estado"] == "interrumpido"


def test_zonas_dibujadas_quedan_como_filtro_por_camara(setup, monkeypatch):
    s = setup
    slug = create(s)
    s.client.put(f"/api/obras/{slug}", headers=ORIGIN, json={"rotaciones": {"camara-sur": 180}})
    zone = [[0, .3], [1, .3], [1, 1], [0, 1]]
    bad = s.client.put(f"/api/obras/{slug}/zonas", headers=ORIGIN, json={"zonas": {"camara-sur": [[0, 0], [2, 0], [1, 1]]}})
    assert bad.status_code == 409
    ok = s.client.put(f"/api/obras/{slug}/zonas", headers=ORIGIN, json={"zonas": {"camara-sur": zone}})
    assert ok.status_code == 200
    views = {v["id"]: v for v in read_json(s.obras.config_path(slug))["detection_filters"]["views"]}
    assert views["camara-sur"]["zone"] == zone and views["camara-sur"]["zone_rotation"] == 180
    assert views["camara-sur"]["path_glob"] == "camara-sur/*" and "zone" not in views["camara-norte"]
    cameras = {c["id"]: c for c in ok.json()["camaras"]}
    assert cameras["camara-sur"]["zone"] == zone


def test_escrituras_solo_desde_la_propia_pagina(setup):
    s = setup
    slug = create(s)
    response = s.client.put(f"/api/obras/{slug}", headers={"Origin": "https://ejemplo.invalid"}, json={"cada_minutos": 0})
    assert response.status_code == 403
    assert s.client.post(f"/api/obras/{slug}/analizar", headers={"Origin": "https://ejemplo.invalid"}).status_code == 403


def test_clases_segun_los_pesos():
    assert class_mapping(["dump_truck", "excavator", "person"]) == {"vagoneta": "dump_truck", "draga": "excavator"}
    assert class_mapping(["vagoneta", "draga", "retroexcavadora"]) == {"vagoneta": "vagoneta", "draga": "draga"}
    assert class_mapping(["car"]) == {}
