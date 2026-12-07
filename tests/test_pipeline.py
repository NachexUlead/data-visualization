"""Temporary byte/pixel fixtures test software; they are never project photographs or evidence."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from obra.analysis import associate, detect, inventory, measurements, prepare_sample, sample_context
from obra.api import create_app, state_for
from obra.inventory import capture_date, capture_time, scan
from obra.storage import read_json, settings, write_json


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "source"
    (root / "view-a").mkdir(parents=True)
    for name, color in [("20260101_120000.jpg", "red"), ("20260101_120500.jpg", "blue"), ("20260101_150000.jpg", "green"), ("unknown.jpg", "white")]:
        Image.new("RGB", (32,24), color).save(root / "view-a" / name)
    (root / "view-b").mkdir()
    (root / "view-b" / "20260101_120000.jpg").write_bytes((root / "view-a" / "20260101_120000.jpg").read_bytes())
    path = tmp_path / "config.json"
    write_json(path, {"images_root": str(root), "output_dir": "results", "capture_timezone": "America/Costa_Rica", "gap_minutes": 120})
    return path, settings(path, True)


def reviewed(c):
    sample = prepare_sample(c, 5)
    path = c["out"] / "reviews" / f"{sample['id']}.json"
    r = read_json(path)
    r.update(target_class="test-class", selection_reason="Synthetic fixture for unit tests only")
    for image in r["images"].values():
        image.update(inspected=True, observations="Unit fixture", view_id="one")
    r["views"] = {"one": {"same_view_verified": True, "time_basis_verified": True, "evidence": "Unit test fixture only"}}
    write_json(path, r)
    return sample


def mock_run(c, sample):
    boxes = [{"id": "0", "class": "test-class", "score": .9, "box": [.1,.1,.8,.8], "appearance": [1,0,0,0,0,0,0,0]*3}]
    run = {"signature": "test", "sample_id": sample["id"], "parameters": {"class": "test-class"}, "images": {e["id"]: {"boxes": boxes} for e in sample["entries"]}}
    write_json(c["out"] / "run.json", run)
    return run


def test_two_machine_classes_share_one_prediction_and_keep_separate_metrics(workspace, monkeypatch, tmp_path):
    path, c = workspace
    scan(c)
    sample = reviewed(c)
    review_path = c["out"] / "reviews" / f"{sample['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["vagoneta", "draga"]
    review["model_class_names"] = {"vagoneta": "dump_truck", "draga": "excavator"}
    write_json(review_path, review)
    rectangles = [[.1, .1, .4, .4], [.5, .5, .9, .9]]
    boxes = [SimpleNamespace(xyxyn=[Mock(tolist=lambda b=box: b)],
                             cls=Mock(item=lambda i=i: i), conf=Mock(item=lambda: .9))
             for i, box in enumerate(rectangles)]
    model = SimpleNamespace(task="detect", names={0: "dump_truck", 1: "excavator", 2: "truck"},
                            predict=Mock(return_value=[SimpleNamespace(boxes=boxes)]))
    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=lambda _: model, __version__="fixture"))
    weights = tmp_path / "pilot.pt"
    weights.write_bytes(b"test weights")
    detect(c, weights)
    assert model.predict.call_args.kwargs["classes"] == [0, 1]

    entry = sample["entries"][0]
    client = TestClient(create_app(path))
    annotation = {"source_sha256": entry["sha256"], "complete": True, "reviewer": "Fixture",
                  "boxes_by_class": {"vagoneta": [rectangles[0]], "draga": []}}
    assert client.put(f"/api/annotations/{entry['id']}", json=annotation).status_code == 200
    response = client.get("/api/timeline").json()["detection"]
    assert response["parameters"]["classes"] == ["draga", "vagoneta"]
    assert [box["class"] for box in response["images"][entry["id"]]["boxes"]] == ["vagoneta", "draga"]
    metrics = client.get("/api/state").json()["metrics"]
    assert metrics["by_class"]["vagoneta"]["true_positives"] == 1
    assert metrics["by_class"]["draga"]["false_positives"] == 1
    assert metrics["by_class"]["draga"]["recall"] is None
    assert metrics["reviewed_images"] == 1


def test_machinery_dataset_keeps_related_captures_in_same_partition(workspace, tmp_path):
    from obra.detection_dataset import export_dataset

    _, c = workspace
    entries = list({e["sha256"]: e for e in scan(c)["entries"]}.values())
    boxes = {"vagoneta": [[.1, .1, .3, .3]], "draga": [[.4, .5, .8, .9]]}
    manifest = {"images": [
        {"path": e["path"], "source_sha256": e["sha256"], "group": "one-session", "split": split,
         "complete": True, "boxes_by_class": boxes}
        for e, split in zip(entries, ("train", "val", "test"))
    ]}
    dest = tmp_path / "export"
    with pytest.raises(ValueError, match="más de una partición"):
        export_dataset(c, manifest, dest)
    assert not dest.exists()

    for index, entry in enumerate(manifest["images"]):
        entry["group"] = f"session-{index}"
    result = export_dataset(c, manifest, dest)
    assert result["splits"]["test"] == {"images": 1, "negatives": 0, "vagoneta": 1, "draga": 1}
    test_label = next((dest / "labels" / "test").glob("*.txt"))
    assert test_label.read_text().splitlines() == ["0 0.2 0.2 0.2 0.2", "1 0.6 0.7 0.4 0.4"]


def test_draga_search_prioritizes_supported_identity_and_invalidates_old_index(workspace):
    from obra.reid import METHOD

    path, c = workspace
    scan(c)
    sample = reviewed(c)
    review_path = c["out"] / "reviews" / f"{sample['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["vagoneta", "draga"]
    write_json(review_path, review)
    entries = {e["path"]: e for e in sample["entries"]}
    query = entries["view-a/20260101_120000.jpg"]
    duplicate = entries["view-b/20260101_120000.jpg"]
    probable = entries["view-a/20260101_120500.jpg"]
    similar = entries["view-a/20260101_150000.jpg"]
    context = {"sample_id": sample["id"], "signature": "unit-fixture"}
    write_json(c["out"] / "run.json", {
        **context, "parameters": {"classes": ["draga", "vagoneta"]},
        "images": {e["id"]: {"source_sha256": e["sha256"], "boxes": [
            {"id": "0", "class": "vagoneta" if e["path"].endswith("unknown.jpg") else "draga"}
        ]} for e in sample["entries"]},
    })
    index = {**context, "method": METHOD, "vectors": {
        e["id"]: {"0": [0.0, 1.0] if e == probable else [1.0, 0.0]} for e in entries.values()
    }}
    write_json(c["out"] / "reid-index.json", index)
    write_json(c["out"] / "reid-review.json", {
        **context, "groups": [{"status": "probable", "evidence": "Fixture",
                              "members": [{"image_id": e["id"], "detection_id": "0", "source_sha256": e["sha256"]}
                                          for e in (query, probable)]}],
    })
    client = TestClient(create_app(path))
    url = f"/api/images/{query['id']}/dragas/0/similar"
    result = client.get(url).json()["matches"]
    assert [(m["image_id"], m["status"]) for m in result] == [(probable["id"], "probable"), (similar["id"], "similar")]
    assert all(m["unit_id"] is None and m["image_id"] != duplicate["id"] for m in result)
    index["signature"] = "old-weights"
    write_json(c["out"] / "reid-index.json", index)
    assert client.get(url).status_code == 409


def test_filename_time_is_inferred_and_invalid_dates_not_repaired():
    assert capture_time("cam_2026-01-31_12-34-56.jpg", "America/Costa_Rica")[0] == "2026-01-31T12:34:56-06:00"
    assert capture_time("20260131123456.jpg", "UTC")[0] == "2026-01-31T12:34:56+00:00"
    assert capture_time("20260230_120000.jpg", "UTC")[0] is None
    assert capture_time("20260131.jpg", "UTC")[0] is None
    assert capture_date("20260131.jpg", None) == "2026-01-31"
    assert capture_date("20260230.jpg", None) is None
    assert capture_time("31-01-2026_12.34.56.jpg", "UTC", "%d-%m-%Y_%H.%M.%S")[0]


def test_inventory_controls_duplicates_gaps_and_read_only(workspace):
    path, c = workspace
    root = c["root"]
    (root / "control.csv").write_text("archivo;observacion\nview-a/20260101_120000.jpg;ok\n20260101_120000.jpg;ambiguous\nabsent.jpg;missing\n;unknown\n", encoding="utf-8")
    (root / "notes.csv").write_text("not a control")
    before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}
    inv = scan(c)
    assert inv["summary"] == {"images": 5, "bytes": sum(p.stat().st_size for p in root.rglob("*.jpg")), "undated": 1, "folders": 2, "duplicate_groups": 1, "gaps": 1}
    assert inv["controls"][0]["counts"] == {"present": 1, "ambiguous": 1, "missing": 1, "unresolved": 1}
    assert inv["gaps"][0]["seconds"] == 10500
    assert all(p.stat().st_mtime_ns == m and p.read_bytes() == b for p,(m,b) in before.items())
    assert inv["processed_at"] != inv["entries"][0]["captured_at"]


def test_incremental_hash_cache_and_explicit_rehash(workspace, monkeypatch):
    _, c = workspace
    first = scan(c)
    spy = Mock(side_effect=AssertionError("Unchanged files must not be hashed again"))
    monkeypatch.setattr("obra.inventory.digest", spy)
    assert scan(c)["entries"] == first["entries"]
    assert not spy.called
    from obra.storage import digest
    spy = Mock(wraps=digest)
    monkeypatch.setattr("obra.inventory.digest", spy)
    scan(c, rehash=True)
    assert spy.call_count == 5


def test_outputs_cannot_be_inside_source(workspace):
    path,c=workspace
    write_json(path, {"images_root": str(c["root"]), "output_dir": str(c["root"] / "output")})
    with pytest.raises(ValueError, match="independientes"):
        settings(path)


def test_symlink_sources_are_skipped(workspace, tmp_path):
    _,c=workspace
    outside=tmp_path / "outside.jpg"
    Image.new("RGB", (2,2)).save(outside)
    (c["root"] / "escape.jpg").symlink_to(outside)
    result=scan(c)
    assert result["skipped_symlinks"] == ["escape.jpg"]
    assert result["summary"]["images"] == 5


def test_sample_is_reproducible_preserves_review_and_invalidates_changes(workspace):
    _,c=workspace
    scan(c)
    sample=reviewed(c)
    assert prepare_sample(c,5)["id"] == sample["id"]
    assert sample_context(c)[1]["target_class"] == "test-class"
    Image.new("RGB", (12,12)).save(c["root"] / sample["entries"][0]["path"])
    scan(c)
    with pytest.raises(ValueError, match="muestra cambió"):
        sample_context(c)


def test_detection_requires_human_inspection_before_model_load(workspace):
    _,c=workspace
    scan(c); prepare_sample(c)
    with pytest.raises(ValueError, match="Elige una clase"):
        detect(c, Path("absent.pt"))


def test_detection_adapter_caches_by_content_and_parameters(workspace, monkeypatch, tmp_path):
    _,c=workspace
    scan(c); sample=reviewed(c)
    weights=tmp_path / "unit-fixture.pt"
    weights.write_bytes(b"not real weights; fake adapter test only")
    tensor=lambda value: SimpleNamespace(item=lambda: value)
    box=SimpleNamespace(xyxyn=[SimpleNamespace(tolist=lambda:[.1,.1,.8,.8])], cls=tensor(0), conf=tensor(.9))
    predict=Mock(return_value=[SimpleNamespace(boxes=[box])])
    model=SimpleNamespace(task="detect", names={0:"test-class"}, predict=predict)
    monkeypatch.setitem(sys.modules,"ultralytics",SimpleNamespace(YOLO=lambda path:model, __version__="unit-fixture"))
    first=detect(c,weights)
    assert predict.call_count==4  # Five paths, four distinct image contents.
    assert first["images"][sample["entries"][0]["id"]]["boxes"][0]["class"]=="test-class"
    assert detect(c,weights)["signature"]==first["signature"]
    assert predict.call_count==4
    assert detect(c,weights,.3)["signature"] != first["signature"]
    assert predict.call_count==8


def test_rotated_inference_maps_boxes_back_to_the_original(workspace,monkeypatch,tmp_path):
    _,c=workspace
    scan(c);sample=reviewed(c)
    weights=tmp_path/'rotation-unit.pt';weights.write_bytes(b'unit fixture only')
    tensor=lambda value:SimpleNamespace(item=lambda:value)
    box=SimpleNamespace(xyxyn=[SimpleNamespace(tolist=lambda:[.1,.2,.7,.8])],cls=tensor(0),conf=tensor(.9))
    model=SimpleNamespace(task='detect',names={0:'test-class'},predict=Mock(return_value=[SimpleNamespace(boxes=[box])]))
    monkeypatch.setitem(sys.modules,'ultralytics',SimpleNamespace(YOLO=lambda path:model,__version__='unit-fixture'))
    result=detect(c,weights,rotation=180)
    output=result['images'][sample['entries'][0]['id']]['boxes'][0]
    assert output['box']==pytest.approx([.3,.2,.9,.8])
    assert result['parameters']['rotation']==180


def test_measurements_only_complete_annotations_and_no_invented_zero_rates(workspace):
    _,c=workspace
    scan(c); sample=reviewed(c); run=mock_run(c,sample)
    initial=measurements(c,sample,run,[])
    assert initial["reviewed_images"]==0 and initial["precision"] is None and initial["recall"] is None
    e=sample["entries"][0]
    gt={"class":"test-class", "source_sha256":e["sha256"], "complete":False, "boxes":[[.1,.1,.8,.8],[.85,.85,.95,.95]]}
    write_json(c["out"] / "annotations" / f"{e['id']}.json",gt)
    assert measurements(c,sample,run,[])["reviewed_images"]==0
    gt["complete"]=True
    write_json(c["out"] / "annotations" / f"{e['id']}.json",gt)
    measured=measurements(c,sample,run,[])
    assert measured["true_positives"]==1 and measured["missed_objects"]==1
    assert measured["precision"]==1 and measured["recall"]==.5


def test_association_gates_views_window_duplicates_and_stale_review(workspace):
    _,c=workspace
    scan(c); sample=reviewed(c); mock_run(c,sample)
    path=c["out"] / "reviews" / f"{sample['id']}.json"
    review=read_json(path)
    review["views"]["one"]["same_view_verified"]=False
    write_json(path,review)
    with pytest.raises(ValueError,match="Verifica"):
        associate(c)
    review["views"]["one"]["same_view_verified"]=True
    write_json(path,review)
    links=associate(c,max_minutes=10)["links"]
    assert len(links)==1 and links[0]["uncertain"] and links[0]["seconds"]==300
    assert state_for(c)["links"]
    review["views"]["one"]["evidence"]="changed verification"
    write_json(path,review)
    assert state_for(c)["links"]==[]


def test_api_original_preview_annotation_validation_and_stale_files(workspace):
    path,c=workspace
    scan(c); sample=reviewed(c); mock_run(c,sample)
    client=TestClient(create_app(path))
    e=sample["entries"][0]
    assert client.get("/api/state").status_code==200
    assert client.get(f"/api/images/{e['id']}/original").content == (c["root"]/e["path"]).read_bytes()
    assert client.get(f"/api/images/{e['id']}/preview").headers["content-type"]=="image/jpeg"
    payload={"source_sha256":e["sha256"],"class_name":"test-class","boxes":[[.1,.1,.8,.8]],"complete":True,"reviewer":"unit test"}
    assert client.put(f"/api/annotations/{e['id']}",json=payload).status_code==200
    payload["boxes"]=[[.8,.1,.1,.8]]
    assert client.put(f"/api/annotations/{e['id']}",json=payload).status_code==422
    assert client.put(f"/api/annotations/{e['id']}",json=payload,headers={"Origin":"https://untrusted.example"}).status_code==403
    assert client.get("/api/images/unknown/original").status_code==404
    (c["root"]/e["path"]).write_bytes(b"changed fixture")
    assert client.get(f"/api/images/{e['id']}/original").status_code==409


def test_pending_source_is_honest(tmp_path):
    path=tmp_path / "config.json"
    write_json(path,{"images_root":None,"output_dir":"output"})
    state=TestClient(create_app(path)).get("/api/state").json()
    assert state["inventory"]["status"]=="pending_source"
    assert state["inventory"]["summary"] is None
    assert state["metrics"]["precision"] is None


def test_timeline_only_reads_existing_detections_without_association(workspace, monkeypatch):
    path, c = workspace
    scan(c); sample = reviewed(c); mock_run(c, sample)
    monkeypatch.setattr("obra.api.active_links", Mock(side_effect=AssertionError("Timeline must not generate or read links")))
    monkeypatch.setattr("obra.api.measurements", Mock(side_effect=AssertionError("Timeline must not compute metrics")))
    response = TestClient(create_app(path)).get("/api/timeline")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    value = response.json()
    assert "metrics" not in value and "links" not in value
    result = value["detection"]["images"][sample["entries"][0]["id"]]
    assert result["boxes"][0] == {"id":"0", "class":"test-class", "score":.9, "box":[.1,.1,.8,.8]}
    assert "appearance" not in result["boxes"][0]


def test_timeline_distinguishes_no_detection_from_unprocessed_and_stale(workspace):
    path, c = workspace
    scan(c); sample = reviewed(c); run = mock_run(c, sample)
    first, second = sample["entries"][:2]
    run["images"][first["id"]]["boxes"] = []
    del run["images"][second["id"]]
    write_json(c["out"] / "run.json", run)
    client = TestClient(create_app(path))
    value = client.get("/api/timeline").json()
    assert value["detection"]["images"][first["id"]]["boxes"] == []
    assert second["id"] not in value["detection"]["images"]
    Image.new("RGB", (10,10), "black").save(c["root"] / first["path"])
    scan(c)
    stale = client.get("/api/timeline").json()
    assert stale["detection"] is None and stale["sample_error"]
    assert stale["inventory"]["entries"]


def test_timeline_without_source_contains_no_demo_images(tmp_path):
    path = tmp_path / "config.json"
    write_json(path, {"images_root":None, "output_dir":"output"})
    response = TestClient(create_app(path)).get("/api/timeline")
    assert response.status_code == 200
    assert response.json()["inventory"]["entries"] == []
    assert response.json()["detection"] is None


def test_preview_concurrent_first_requests_get_whole_jpeg(workspace):
    from concurrent.futures import ThreadPoolExecutor
    from io import BytesIO
    path,c=workspace
    big=c["root"]/"view-a"/"20260101_120000.jpg"
    Image.effect_noise((1400,1000),80).convert("RGB").save(big, quality=95)
    inv=scan(c)
    e=next(x for x in inv["entries"] if x["path"].endswith("view-a/20260101_120000.jpg"))
    client=TestClient(create_app(path))
    with ThreadPoolExecutor(8) as pool:
        responses=list(pool.map(lambda _: client.get(f"/api/images/{e['id']}/preview"), range(8)))
    for r in responses:
        assert r.status_code==200
        Image.open(BytesIO(r.content)).load()
    previews=c["out"]/"previews"
    assert [p.name for p in previews.iterdir()]==[f"{e['sha256']}.jpg"]
