"""Video timelapse con fotos sintéticas; nunca fotos del proyecto."""
import json
import subprocess
import sys
from collections import namedtuple
from io import BytesIO

import av
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from obra import timelapse
from obra.analysis import prepare_sample
from obra.api import create_app
from obra.inventory import scan
from obra.storage import read_json, settings, write_json
from obra.timelapse import export, join_parts, list_exports, select

SIZE = (160, 120)
LEFT, ROAD = [.05, .4, .45, .9], [.55, .05, .95, .3]
# 12 fotos de día en la cámara principal, 2 de noche, 1 sin fecha y 3 en otra carpeta.
DAY = [f"202601{d:02d}_{h:02d}0000" for d in (1, 2, 3) for h in (8, 10, 12, 14)]
NIGHT = ["20260101_230000", "20260102_030000"]
OTHER = ["patio/20260101_090000", "patio/20260101_110000", "patio/20260102_090000"]


def build(tmp_path, filters=None, extra=None):
    root = tmp_path / "source" / "camara"
    (root / "patio").mkdir(parents=True)
    for i, name in enumerate(DAY + NIGHT + OTHER):
        dark = name in NIGHT
        color = (8, 8, 8) if dark else (60 + i * 9 % 180, 120, 90 + i * 5 % 120)
        Image.new("RGB", SIZE, color).save(root / f"{name}.jpg")
    Image.new("RGB", SIZE, (90, 90, 90)).save(root / "sin-fecha.jpg")
    path = tmp_path / "config.json"
    config = {"images_root": str(root.parent), "output_dir": "results", "obra_name": "Obra de prueba", **(extra or {})}
    if filters:
        config["detection_filters"] = filters
    write_json(path, config)
    c = settings(path, True)
    scan(c)
    return path, c


def add_detection(c, states=None):
    sample = prepare_sample(c, 50)
    review_path = c["out"] / "reviews" / f"{sample['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["vagoneta", "draga"]
    write_json(review_path, review)
    ids = {e["path"].split("/", 1)[1][:-4]: e["id"] for e in sample["entries"]}

    def box(i, cls, where, score=.9):
        return {"id": str(i), "class": cls, "score": score, "box": where}

    images = {ids[n]: {"boxes": []} for n in ids}
    images[ids["20260101_080000"]] = {"boxes": [box(0, "draga", LEFT), box(1, "vagoneta", ROAD)]}
    images[ids["20260101_100000"]] = {"boxes": [box(0, "draga", LEFT), box(1, "draga", ROAD, .1)]}
    images[ids["20260102_100000"]] = {"boxes": [box(0, "vagoneta", ROAD)]}
    run = {"signature": "fixture", "sample_id": sample["id"],
           "parameters": {"classes": ["draga", "vagoneta"], "confidence": .25, "weights_name": "fixture.pt"},
           "images": images}
    write_json(c["out"] / "run.json", run)
    if states:
        from obra.work_state import METHOD
        write_json(c["out"] / "work-state.json", {
            "method": METHOD, "signature": "fixture", "sample_id": sample["id"], "parameters": {}, "boxes": {},
            "images": {ids[name]: {"boxes": {"0": {"class": "draga", "state": state}}} for name, state in states.items()}})
    return ids


def frames_in(path):
    with av.open(str(path)) as video:
        return sum(1 for _ in video.decode(video=0))


def test_plan_keeps_only_useful_day_photos_of_one_camera(tmp_path):
    path, c = build(tmp_path)
    plan = select(c)
    s = plan["summary"]
    assert plan["mode"] == "carpetas" and plan["view"] == "camara" and plan["view_label"] == "Carpeta «camara»"
    assert [v["id"] for v in plan["views"]] == ["camara", "camara/patio"]
    # 12 de día; fuera las 2 de noche (06:00–18:00 por omisión) y la que no tiene fecha.
    assert s["frames"] == 12 and s["photos_in_range"] == 15
    assert s["skipped"] == {"noche": 2, "sin_fecha": 1}
    assert s["first"].startswith("2026-01-01T08:00") and s["last"].startswith("2026-01-03T14:00")
    assert s["seconds"] == 1.5 and s["parts"] == 1
    # Nunca agranda: las fotos miden 160 px de ancho.
    assert (s["width"], s["height"]) == (160, 120)
    assert "_frames" not in timelapse.public(plan)
    assert plan["stem"].startswith("timelapse-Obra-de-prueba-camara-inicio_fin-")
    assert timelapse._safe("Obra sintética / Ñandú") == "Obra-sintetica-Nandu"


def test_plan_filters_dates_spacing_max_frames_and_view(tmp_path):
    path, c = build(tmp_path)
    assert select(c, {"date_from": "2026-01-02", "date_to": "2026-01-02"})["summary"]["frames"] == 4
    spaced = select(c, {"every_minutes": 180})["summary"]
    assert spaced["frames"] == 6 and spaced["skipped"]["espaciado"] == 6  # 08 y 12 h de cada día
    capped = select(c, {"max_frames": 3})
    assert [f["entry"]["captured_at"][:13] for f in capped["_frames"]] == \
        ["2026-01-01T08", "2026-01-02T12", "2026-01-03T14"]
    assert select(c, {"view": "camara/patio"})["summary"]["frames"] == 3
    assert select(c, {"include_night": True})["summary"]["frames"] == 14
    with pytest.raises(ValueError, match="no tiene fotos"):
        select(c, {"view": "otra"})
    with pytest.raises(ValueError, match="posterior"):
        select(c, {"date_from": "2026-01-03", "date_to": "2026-01-01"})
    with pytest.raises(ValueError, match="fps"):
        select(c, {"fps": 0})


def test_quality_flags_and_unusable_periods_are_left_out(tmp_path):
    path, c = build(tmp_path, extra={"daylight": ["07:00", "13:00"],
                                     "camera_periods": [{"name": "pruebas", "to": "2026-01-01T23:59:59",
                                                         "usable": False}]})
    inv = read_json(c["out"] / "inventory.json")
    blurry = next(e for e in inv["entries"] if e["path"].endswith("20260102_080000.jpg"))
    from obra.storage import source_key
    write_json(c["out"] / "quality.json", {"images": {blurry["id"]: {"source_key": source_key(blurry), "flags": ["borrosa"]}}})
    s = select(c)["summary"]
    # Día 1 no usable; daylight 07–13 deja 08, 10 y 12 h de los días 2 y 3, menos la borrosa.
    assert s["frames"] == 5
    assert s["skipped"]["periodo_no_usable"] == 5 and s["skipped"]["borrosa"] == 1


def test_detection_views_boxes_and_only_machines(tmp_path):
    filters = {"views": [{"id": "frente", "path_glob": "camara/2026*", "description": "Frente de obra"},
                         {"id": "patio", "path_glob": "camara/patio/*"}]}
    path, c = build(tmp_path, filters)
    add_detection(c)
    plan = select(c, {"boxes": True})
    assert plan["mode"] == "vistas" and plan["view"] == "frente" and plan["view_label"] == "Frente de obra"
    assert plan["summary"]["with_machines"] == 3 and plan["summary"]["processed"] == 12
    boxes = {f["entry"]["captured_at"][:13]: [b["class"] for b in f["boxes"]] for f in plan["_frames"] if f["boxes"]}
    # La draga de confianza 0,1 queda bajo el umbral del modelo.
    assert boxes == {"2026-01-01T08": ["draga", "vagoneta"], "2026-01-01T10": ["draga"], "2026-01-02T10": ["vagoneta"]}
    only = select(c, {"only_machines": True, "classes": ["draga"]})
    assert only["summary"]["frames"] == 2 and only["summary"]["skipped"]["sin_maquinaria"] == 10


def test_render_draws_boxes_band_and_rotates(tmp_path):
    path, c = build(tmp_path)
    add_detection(c, {"20260101_080000": "trabajando"})
    plan = select(c, {"work_state": True, "width": 640})
    assert plan["options"]["boxes"] is True and plan["work_state"]["available"] is True
    frame = plan["_frames"][0]
    image = timelapse.render_frame(c, frame, plan, (160, 120))
    assert image.size == (160, 120)
    # La caja de la draga (borde ámbar o etiqueta verde) cambia píxeles en su borde izquierdo.
    plain = timelapse.render_frame(c, {**frame, "boxes": []}, plan, (160, 120))
    x, y = int(LEFT[0] * 160) + 1, int((LEFT[1] + LEFT[3]) / 2 * 120)
    assert image.getpixel((x, y)) != plain.getpixel((x, y))
    # Franja inferior oscura con el texto.
    assert sum(image.getpixel((80, 117))) < sum(plain.crop((0, 0, 160, 60)).resize((1, 1)).getpixel((0, 0)))
    rotated = timelapse.render_frame(c, {**frame, "rotation": 180}, plan, (160, 120))
    assert rotated.getpixel((160 - x - 1, 120 - y - 1)) != plain.getpixel((160 - x - 1, 120 - y - 1))


def test_export_writes_parts_streams_and_joins(tmp_path):
    path, c = build(tmp_path)
    seen = []
    result = export(c, {"part_frames": 5, "fps": 4}, progress=lambda d, t: seen.append((d, t)))
    assert result["status"] == "completo" and result["encoded_frames"] == 12
    assert [p["frames"] for p in result["parts"]] == [5, 5, 2]
    folder = c["out"] / "timelapses" / result["stem"]
    for part in result["parts"]:
        assert frames_in(folder / part["file"]) == part["frames"]
    assert not list(folder.glob("*.part")) and seen[-1] == (12, 12)
    # Sin imágenes intermedias en disco: solo las partes y el manifiesto.
    assert sorted(p.suffix for p in folder.iterdir()) == [".json", ".mp4", ".mp4", ".mp4"]
    # Repetir no recodifica: retoma lo ya hecho.
    again = export(c, {"part_frames": 5, "fps": 4})
    assert again["encoded_frames"] == 0
    joined = join_parts(c, result["stem"])
    assert joined["joined"]["frames"] == 12 and joined["parts"] == []
    video = folder / joined["joined"]["file"]
    assert frames_in(video) == 12
    with av.open(str(video)) as v:
        assert float(v.duration / 1_000_000) == pytest.approx(3.0, abs=.3)
    assert [p.name for p in folder.glob("*.mp4")] == [video.name]
    assert export(c, {"part_frames": 5, "fps": 4})["encoded_frames"] == 0


def test_export_resumes_after_a_lost_part_and_stops_when_disk_is_low(tmp_path, monkeypatch):
    path, c = build(tmp_path)
    first = export(c, {"part_frames": 5})
    folder = c["out"] / "timelapses" / first["stem"]
    (folder / first["parts"][1]["file"]).unlink()
    assert export(c, {"part_frames": 5})["encoded_frames"] == 5

    Usage = namedtuple("Usage", "total used free")
    real = timelapse.shutil.disk_usage
    calls = {"n": 0}

    def low(path):
        calls["n"] += 1
        # Primera consulta (plan) y primera parte: espacio de sobra; luego casi lleno.
        return real(path) if calls["n"] <= 2 else Usage(10 ** 9, 10 ** 9 - 10 ** 6, 10 ** 6)

    monkeypatch.setattr(timelapse.shutil, "disk_usage", low)
    stopped = export(c, {"part_frames": 5, "fps": 6})
    assert stopped["status"] == "sin_espacio" and "parte 2 de 3" in stopped["message"]
    assert len(stopped["parts"]) == 1
    monkeypatch.setattr(timelapse.shutil, "disk_usage", real)
    resumed = export(c, {"part_frames": 5, "fps": 6})
    assert resumed["status"] == "completo" and resumed["encoded_frames"] == 7


def test_cancel_keeps_finished_parts(tmp_path):
    import threading
    path, c = build(tmp_path)
    cancel = threading.Event()

    def progress(done, total):
        if done == 6:
            cancel.set()

    result = export(c, {"part_frames": 5}, cancel=cancel, progress=progress)
    assert result["status"] == "cancelado" and len(result["parts"]) == 1
    folder = c["out"] / "timelapses" / result["stem"]
    assert sorted(p.name for p in folder.glob("*.mp4")) == [result["parts"][0]["file"]]
    assert not list(folder.glob("*.part"))


def test_api_plan_job_download_and_delete(tmp_path):
    path, c = build(tmp_path)
    add_detection(c)
    client = TestClient(create_app(path))
    plan = client.get("/api/timelapse", params={"boxes": "true", "every_minutes": 120}).json()
    assert plan["summary"]["frames"] == 12 and plan["options"]["boxes"] is True
    assert plan["available_classes"] == ["draga", "vagoneta"] and plan["exports"] == []
    started = client.post("/api/timelapse", json={"boxes": True, "part_frames": 5, "join": True})
    assert started.status_code == 202 and started.json()["state"] == "en_curso"
    import time
    for _ in range(200):
        status = client.get("/api/timelapse/job").json()
        if status["state"] != "en_curso":
            break
        time.sleep(.05)
    assert status["state"] == "completo", status
    exports = client.get("/api/timelapse/exports").json()
    assert len(exports) == 1 and len(exports[0]["files"]) == 1
    item = exports[0]
    video = client.get(f"/api/timelapse/exports/{item['stem']}/{item['files'][0]['file']}")
    assert video.status_code == 200 and video.headers["content-type"] == "video/mp4"
    with av.open(BytesIO(video.content)) as v:
        assert sum(1 for _ in v.decode(video=0)) == 12
    assert client.get(f"/api/timelapse/exports/{item['stem']}/..%2Fmanifest.json").status_code == 404
    assert client.get("/api/timelapse/exports/..%2F..%2Fresults/x.mp4").status_code in (404, 409)
    assert client.delete(f"/api/timelapse/exports/{item['stem']}").json()["freed_bytes"] > 0
    assert list_exports(c) == []
    assert client.post("/api/timelapse", json={"view": "camara/patio", "date_from": "2026-01-02"}).status_code == 409
    assert client.post("/api/timelapse", json={"fps": 0}).status_code == 422


def test_web_limit_and_rejects_foreign_origin(tmp_path, monkeypatch):
    path, c = build(tmp_path)
    monkeypatch.setattr(timelapse, "WEB_MAX_FRAMES", 5)
    client = TestClient(create_app(path))
    response = client.post("/api/timelapse", json={})
    assert response.status_code == 409 and "obra timelapse" in response.json()["detail"]
    assert client.post("/api/timelapse", json={}, headers={"origin": "http://otro.example"}).status_code == 403


def test_backup_skips_videos(tmp_path):
    from obra.backup import plan as backup_plan
    path, c = build(tmp_path)
    export(c, {"part_frames": 20})
    value = backup_plan(c["out"])
    assert not any("timelapses" in f for f in value["files"])
    assert "video timelapse (se vuelve a generar)" in value["excluded"]


def test_cli_dry_run_and_export(tmp_path):
    path, c = build(tmp_path)
    dry = subprocess.run([sys.executable, "-m", "obra.cli", "--config", str(path), "timelapse", "--dry-run",
                          "--every-minutes", "240"], capture_output=True, text=True, check=True)
    value = json.loads(dry.stdout)
    assert value["summary"]["frames"] == 6
    assert not list((c["out"] / "timelapses").glob("*/manifest.json"))
    done = subprocess.run([sys.executable, "-m", "obra.cli", "--config", str(path), "timelapse", "--part-frames", "2",
                           "--join", "--view", "camara/patio", "--include-night"], capture_output=True, text=True, check=True)
    value = json.loads(done.stdout)
    assert value["status"] == "completo" and value["joined"]["frames"] == 3
