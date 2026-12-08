import numpy as np
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from obra.api import create_app
from obra.inventory import scan
from obra.storage import settings, write_json


def test_temporal_aligns_translation_and_measures_only_common_area(tmp_path):
    directory = tmp_path / "photos"
    camera = directory / "cam-1"
    camera.mkdir(parents=True)
    rng = np.random.default_rng(17)
    original = Image.fromarray(rng.integers(0, 256, (120, 160), dtype=np.uint8))
    original.save(camera / "20260101_080000.png")
    shifted = Image.new("L", original.size)
    shifted.paste(original, (6, 4))
    ImageDraw.Draw(shifted).rectangle((72, 63, 96, 84), fill=250)
    shifted.save(camera / "20260102_080000.png")
    other = directory / "cam-2"
    other.mkdir()
    original.save(other / "20260103_080000.png")
    config = tmp_path / "config.json"
    write_json(config, {"images_root": str(directory), "output_dir": "results"})
    result = scan(settings(config))
    before, after, other = [entry["id"] for entry in result["entries"]]
    client = TestClient(create_app(config))
    response = client.get("/api/temporal", params={"before": before, "after": after})
    assert response.status_code == 200
    value = response.json()
    assert value["shift"] == [6, 4]
    assert 85 < value["overlap_percent"] < 100
    assert 0 < value["changed_percent"] < 10
    assert value["map"].startswith("data:image/jpeg;base64,")
    assert client.get("/api/temporal", params={"before": before, "after": other}).status_code == 409
    assert client.get("/api/temporal", params={"before": before, "after": before}).status_code == 409
