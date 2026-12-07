"""Sección «Unidades»: junta estancias seguidas y unidades confirmadas sin inventar identidades."""
from obra.storage import read_json, write_json
from test_unit_tracks import A, B, tracks_workspace


def test_units_lists_stays_and_only_confirmed_units_have_an_id(tmp_path):
    from obra.units import units

    c, e = tracks_workspace(tmp_path, {
        "20260310_080000.jpg": [A], "20260310_080500.jpg": [A], "20260310_081000.jpg": [A],
        "20260311_080000.jpg": [A], "20260311_090000.jpg": [B]})
    value = units(c)
    assert value["dragas"] == 5
    assert value["confirmed"] == []
    assert value["summary"]["tracks"] == 1
    track = value["tracks"][0]
    assert track["photos"] == 3 and track["unit_ids"] == []
    assert track["start"].startswith("2026-03-10")

    sample = read_json(c["out"] / "sample.json")
    first, other_day = e["20260310_080000.jpg"], e["20260311_080000.jpg"]
    write_json(c["out"] / "reid-review.json", {"sample_id": sample["id"], "signature": "tracks-fixture", "groups": [
        {"status": "confirmed", "unit_id": "EXC-07", "evidence": "Número 07 en la cabina",
         "members": [{"image_id": first["id"], "detection_id": "0", "source_sha256": first["sha256"]},
                     {"image_id": other_day["id"], "detection_id": "0", "source_sha256": other_day["sha256"]}]},
        {"status": "confirmed", "unit_id": "SIN-EVIDENCIA", "evidence": " ",
         "members": [{"image_id": first["id"], "detection_id": "0", "source_sha256": first["sha256"]}]},
        {"status": "confirmed", "unit_id": "FOTO-CAMBIADA", "evidence": "golpe",
         "members": [{"image_id": first["id"], "detection_id": "0", "source_sha256": "otra"}]}]})
    value = units(c)
    assert [u["unit_id"] for u in value["confirmed"]] == ["EXC-07"]
    unit = value["confirmed"][0]
    assert unit["photos"] == 2 and unit["days"] == ["2026-03-10", "2026-03-11"]
    assert value["tracks"][0]["unit_ids"] == ["EXC-07"]


def test_units_route(tmp_path):
    from fastapi.testclient import TestClient
    from obra.api import create_app

    tracks_workspace(tmp_path, {"20260310_080000.jpg": [A], "20260310_080500.jpg": [A]})
    body = TestClient(create_app(tmp_path / "config.json")).get("/api/unidades").json()
    assert body["summary"] == {"units": 0, "tracks": 1, "tracked_photos": 2}
