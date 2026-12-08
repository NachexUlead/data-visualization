from fastapi.testclient import TestClient

from obra.api import create_app
from obra.obras import Obras
from obra.storage import write_json


def test_temporal_catalog_serves_registered_works_without_editing_them(tmp_path):
    root = tmp_path / "works"
    obra = root / "proeri"
    write_json(obra / "obra.json", {"nombre": "Proeri", "creada": "2026-04-16"})
    write_json(obra / "config.json", {"obra_name": "Proeri", "output_dir": "results"})
    client = TestClient(create_app(obra / "config.json", obras=Obras(root)))
    assert client.get("/api/obras").json() == {
        "obras": [{"slug": "proeri", "nombre": "Proeri", "url": "/obras/proeri/"}]}
    assert client.get("/obras/proeri/api/timeline").json()["obra_name"] == "Proeri"
    assert client.get("/obras/inexistente/api/timeline").status_code == 404
    assert client.post("/api/obras/proeri/analizar").status_code in (404, 405)
