"""Bounded in-memory fixtures; no project photos and no real Drive network in unit tests."""
import io
import json
import sys
import urllib.error
from email.message import Message
from unittest.mock import Mock
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from obra.analysis import associate, detect, prepare_sample, sample_context
from obra.api import create_app
from obra.container_start import seed_drive_catalog
from obra.drive import DriveError, folder_id_from_url, index_references, read_image
from obra.storage import read_json, settings, source_key, write_json


@pytest.mark.parametrize("suffix", ["", "/", "?usp=sharing", "#ignored-fragment"])
def test_drive_folder_configured_at_runtime_not_embedded_in_json(tmp_path, monkeypatch, suffix):
    path = tmp_path / "config.json"
    write_json(path, {"source_type":"drive_public", "output_dir":"results"})
    monkeypatch.setenv("OBRA_DRIVE_FOLDER_URL", "https://drive.google.com/drive/folders/folder_env_fixture"+suffix)
    value = settings(path)
    assert value["drive_folder_id"] == "folder_env_fixture"
    assert "folder_env_fixture" not in path.read_text()
    assert not value["out"].exists()


def test_drive_environment_takes_precedence_and_local_source_ignores_it(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    write_json(path, {"source_type":"drive_public", "drive_folder_id":"folder_config"})
    monkeypatch.setenv("OBRA_DRIVE_FOLDER_URL", "https://drive.google.com/drive/u/0/folders/folder_env_fixture")
    assert settings(path)["drive_folder_id"] == "folder_env_fixture"
    write_json(path, {"images_root":None})
    assert settings(path)["source_type"] == "local"


def test_missing_drive_environment_has_actionable_error(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    write_json(path, {"source_type":"drive_public"})
    monkeypatch.delenv("OBRA_DRIVE_FOLDER_URL", raising=False)
    with pytest.raises(ValueError, match="Configura OBRA_DRIVE_FOLDER_URL"):
        settings(path)


@pytest.mark.parametrize("value", [
    "http://drive.google.com/drive/folders/folder_env_fixture",
    "https://drive.google.com.attacker.invalid/drive/folders/folder_env_fixture",
    "https://user:private_value@drive.google.com/drive/folders/folder_env_fixture",
    "https://drive.google.com:443/drive/folders/folder_env_fixture",
    "https://drive.google.com/file/d/image_env_fixture/view",
    "https://drive.google.com/drive/folders/../folder_env_fixture",
    "not-a-folder-private-value", "https://drive.google.com:invalid/drive/folders/folder_env_fixture",
])
def test_invalid_drive_url_rejected_without_echoing_the_value(value):
    with pytest.raises(ValueError) as error:
        folder_id_from_url(value)
    assert value not in str(error.value)
    assert "private_value" not in str(error.value)


@pytest.fixture
def remote(tmp_path):
    output=io.BytesIO()
    Image.new("RGB",(32,24),"blue").save(output,format="JPEG")
    payload=output.getvalue()
    config=tmp_path / "config.json"
    write_json(config,{"source_type":"drive_public", "drive_folder_id":"folder_unit_fixture", "output_dir":"results"})
    c=settings(config,True)
    manifest={"folder_id":"folder_unit_fixture","folder_name":"unit fixture", "observed_at":"2026-01-01T18:00:00+00:00", "files":[
        {"id":"image_unit_first", "parent_id":"folder_unit_day", "name":"20260101-120000.jpg", "folder":"20260101", "mime_type":"image/jpeg", "size_bytes":len(payload), "modified_time":"2026-01-01T18:00:01+00:00"},
        {"id":"image_unit_second", "parent_id":"folder_unit_day", "name":"20260101-120500.jpg", "folder":"20260101", "mime_type":"image/jpeg", "size_bytes":len(payload), "modified_time":"2026-01-01T18:05:01+00:00"}
    ]}
    return config,c,manifest,payload


def response(payload,mime="image/jpeg",length=None):
    stream=io.BytesIO(payload)
    stream.headers=Message()
    stream.headers["Content-Type"]=mime
    stream.headers["Content-Length"]=str(len(payload) if length is None else length)
    return stream


def test_index_uses_metadata_only_and_marks_unknown_measurements(remote,monkeypatch):
    _,c,manifest,payload=remote
    network=Mock(side_effect=AssertionError("Indexing must not request photo bytes"))
    monkeypatch.setattr("urllib.request.urlopen",network)
    inv=index_references(c,manifest)
    assert not network.called
    assert inv["summary"]["images"]==2 and inv["scope"]=="partial_selection"
    assert inv["summary"]["duplicate_groups"] is None and inv["summary"]["gaps"] is None
    assert inv["entries"][0]["sha256"] is None
    assert inv["entries"][0]["captured_at"]=="2026-01-01T12:00:00-06:00"
    assert source_key(inv["entries"][0]) != source_key(inv["entries"][1])
    assert list(c["out"].rglob("*.jpg"))==[]


@pytest.mark.parametrize("change",["other_root","bad_id","escape","duplicate_id"])
def test_invalid_references_are_rejected(remote,change):
    _,c,manifest,_=remote
    if change=="other_root": manifest["folder_id"]="other_folder_unit"
    if change=="bad_id": manifest["files"][0]["id"]="../../escape"
    if change=="escape": manifest["files"][0]["folder"]="../outside"
    if change=="duplicate_id": manifest["files"][1]["id"]=manifest["files"][0]["id"]
    with pytest.raises(ValueError): index_references(c,manifest)


def test_public_read_on_each_request_and_checksum_only_persistence(remote,monkeypatch):
    _,c,manifest,payload=remote
    inv=index_references(c,manifest); e=inv["entries"][0]
    fetch=Mock(side_effect=lambda *a,**kw:response(payload))
    monkeypatch.setattr("urllib.request.urlopen",fetch)
    assert read_image(c,e)[0]==payload
    assert read_image(c,e)[0]==payload
    assert fetch.call_count==2
    files=list(c["out"].rglob("*"))
    assert all(p.suffix==".json" for p in files if p.is_file())
    observation=read_json(c["out"] / "remote-observations" / f"{source_key(e)}.json")
    assert len(observation["sha256"])==64 and "payload" not in observation
    # Same byte count is not enough: a changed content is rejected after the first observation.
    monkeypatch.setattr("urllib.request.urlopen",lambda *a,**kw:response(payload[:-1]+bytes([payload[-1]^1])))
    with pytest.raises(DriveError,match="cambió"):read_image(c,e)


@pytest.mark.parametrize("kind",["login_html","denied","timeout","too_large","changed_size"])
def test_remote_errors_are_bounded_and_do_not_create_photos(remote,monkeypatch,kind):
    _,c,manifest,payload=remote
    e=index_references(c,manifest)["entries"][0]
    def fetch(*a,**kw):
        if kind=="login_html":return response(b"<html>sign in</html>","text/html")
        if kind=="denied":raise urllib.error.HTTPError("url",403,"denied",{},None)
        if kind=="timeout":raise TimeoutError()
        if kind=="too_large":return response(payload,length=c["remote_max_bytes"]+1)
        return response(payload+b"changed")
    monkeypatch.setattr("urllib.request.urlopen",fetch)
    with pytest.raises(DriveError):read_image(c,e)
    assert not (c["out"]/"remote-observations").exists()


def test_api_previews_and_originals_use_ram_without_image_cache(remote,monkeypatch):
    config,c,manifest,payload=remote
    inv=index_references(c,manifest); e=inv["entries"][0]
    sample=prepare_sample(c,2)
    review_path=c["out"] / "reviews" / f"{sample['id']}.json"
    review=read_json(review_path); review["target_class"]="unit-class"; write_json(review_path,review)
    fetch=Mock(side_effect=lambda *a,**kw:response(payload))
    monkeypatch.setattr("urllib.request.urlopen",fetch)
    client=TestClient(create_app(config))
    assert client.get("/api/state").status_code==200 and fetch.call_count==0
    original=client.get(f"/api/images/{e['id']}/original")
    assert original.content==payload and original.headers["cache-control"]=="no-store"
    preview=client.get(f"/api/images/{e['id']}/preview")
    assert preview.status_code==200 and preview.headers["cache-control"]=="no-store"
    assert Image.open(io.BytesIO(preview.content)).size==(32,24)
    assert client.get("/api/images/arbitrary-google-id/original").status_code==404
    assert not (c["out"] / "previews").exists()
    assert all(p.suffix==".json" for p in c["out"].rglob("*") if p.is_file())


def test_metadata_change_invalidates_sample(remote):
    _,c,manifest,_=remote
    index_references(c,manifest); prepare_sample(c,2)
    manifest["files"][0]["modified_time"]="2026-01-02T18:00:01+00:00"
    index_references(c,manifest)
    with pytest.raises(ValueError,match="muestra cambió"):sample_context(c)


def test_docker_seed_preserves_existing_inventory(remote, tmp_path):
    config, c, manifest, _ = remote
    seed = tmp_path / "seed.json"
    write_json(seed, manifest)
    seed_drive_catalog(config, seed)
    inventory_file = c["out"] / "inventory.json"
    inventory = read_json(inventory_file)
    assert inventory["summary"]["images"] == len(manifest["files"])

    inventory["source_name"] = "Catálogo actualizado por el operador"
    write_json(inventory_file, inventory)
    seed_drive_catalog(config, seed)
    assert read_json(inventory_file) == inventory


def test_docker_seed_skips_other_drive_folders(remote, tmp_path):
    config, c, manifest, _ = remote
    seed = tmp_path / "seed.json"
    write_json(seed, {**manifest, "folder_id": "other_folder_unit"})
    seed_drive_catalog(config, seed)
    assert not (c["out"] / "inventory.json").exists()


def test_unknown_remote_hashes_are_not_treated_as_duplicates(remote):
    _,c,manifest,_=remote
    inv=index_references(c,manifest); sample=prepare_sample(c,2)
    path=c["out"] / "reviews" / f"{sample['id']}.json"; review=read_json(path)
    review["target_class"]="unit-class"
    for item in review["images"].values():item.update(view_id="view-unit")
    review["views"]={"view-unit":{"same_view_verified":True,"time_basis_verified":True,"evidence":"unit fixture only"}}
    write_json(path,review)
    box={"id":"0","class":"unit-class","score":.9,"box":[.1,.1,.8,.8],"appearance":[1.0]*24}
    write_json(c["out"] / "run.json",{"signature":"test","sample_id":sample["id"],"parameters":{"class":"unit-class"},"images":{e["id"]:{"boxes":[box]} for e in inv["entries"]}})
    assert len(associate(c,10)["links"])==1


def test_detection_of_remote_sample_uses_memory_and_reuses_inference(remote,monkeypatch,tmp_path):
    _,c,manifest,payload=remote
    index_references(c,manifest); sample=prepare_sample(c,2)
    path=c["out"] / "reviews" / f"{sample['id']}.json"; review=read_json(path)
    review.update(target_class="unit-class",selection_reason="Unit fixture only")
    for item in review["images"].values():item.update(inspected=True,observations="In-memory unit fixture")
    write_json(path,review)
    monkeypatch.setattr("urllib.request.urlopen",lambda *a,**kw:response(payload))
    prediction=Mock(return_value=[SimpleNamespace(boxes=[])])
    model=SimpleNamespace(task="detect",names={0:"unit-class"},predict=prediction)
    monkeypatch.setitem(sys.modules,"ultralytics",SimpleNamespace(YOLO=lambda path:model,__version__="unit-fixture"))
    weights=tmp_path / "unit.pt"; weights.write_bytes(b"fake weights used only by mock")
    run=detect(c,weights)
    assert prediction.call_count==2
    detect(c,weights)
    assert prediction.call_count==2
    assert all(len(result["source_sha256"])==64 and result["source_key"].startswith("drive-") for result in run["images"].values())
    assert not (c["out"] / "previews").exists()
    assert all(p.suffix==".json" for p in c["out"].rglob("*") if p.is_file())
