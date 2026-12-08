"""Respaldo y restauración de la carpeta de resultados, con datos sintéticos."""
import io
import json
import subprocess
import sys
import tarfile

import pytest

from obra import backup
from obra.backup import BackupError, create, plan, restore


def make_data(root):
    files = {
        "inventory.json": '{"entries": []}',
        "reviews/s1.json": '{"target_classes": ["draga"]}',
        "annotations/a.json": '{"boxes": [1, 2]}',
        "reid-index.json": '{"items": ["ñandú"]}',
        "detections/sig/abc.json": '{"boxes": []}',
        "work-state.json": "{}",
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    for rel in ("previews/x.jpg", "ultralytics/settings.json", "mapas-calor/m.png", "fotos/f.JPG", "modelo.pt",
                "inventory.json.tmp"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(b"x" * 100)
    return files


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_round_trip_into_empty_folder(tmp_path):
    data = tmp_path / "data"
    files = make_data(data)
    result = create(data, tmp_path / "respaldos", log=lambda _: None)
    archive = tmp_path / "respaldos" / result["archive"].rsplit("/", 1)[1]
    assert result["written"] and result["files"] == len(files)
    assert (archive.parent / (archive.name + ".sha256")).read_text().split()[0] == result["archive_sha256"]
    with tarfile.open(archive) as tar:
        names = tar.getnames()
    assert names[-1] == "manifest.json"
    assert sorted(n[5:] for n in names[:-1]) == sorted(files)
    assert not any(n.endswith((".jpg", ".png", ".JPG", ".pt", ".tmp")) or "ultralytics" in n for n in names)

    target = tmp_path / "nuevo"
    out = restore(archive, target, log=lambda _: None)
    assert out["restored"] and out["files"] == len(files)
    assert snapshot(target) == {rel: text.encode() for rel, text in files.items()}
    assert not any(p.name.startswith(".restaurando-") for p in target.iterdir())


def test_plan_reports_exclusions(tmp_path):
    make_data(tmp_path)
    p = plan(tmp_path)
    counts = {reason: value["files"] for reason, value in p["excluded"].items()}
    assert counts == {"foto o video": 2, "pesos de modelo": 1, "vista previa de foto": 1,
                      "configuración de Ultralytics": 1, "archivo temporal": 1}
    assert len(p["files"]) == 6 and p["total_bytes"] == sum(f["size"] for f in p["files"])


def test_dry_run_writes_nothing_and_size_limits(tmp_path, monkeypatch):
    data = tmp_path / "data"
    make_data(data)
    out = tmp_path / "out"
    result = create(data, out, dry_run=True, log=lambda _: None)
    assert not result["written"] and not out.exists()
    with pytest.raises(BackupError, match="--yes"):
        create(data, out, limit_gb=1e-9, log=lambda _: None)
    assert not out.exists()
    assert create(data, out, limit_gb=1e-9, yes=True, log=lambda _: None)["written"]
    monkeypatch.setattr(backup, "_free", lambda _: 1000)
    with pytest.raises(BackupError, match="Poco espacio"):
        create(data, tmp_path / "otro", log=lambda _: None)


def test_refuses_output_inside_data_and_existing_file(tmp_path):
    data = tmp_path / "data"
    make_data(data)
    with pytest.raises(BackupError, match="dentro"):
        create(data, data / "respaldos", log=lambda _: None)
    target = tmp_path / "r.tar.gz"
    create(data, target, log=lambda _: None)
    with pytest.raises(BackupError, match="no se sobrescribe"):
        create(data, target, log=lambda _: None)


def test_restore_conflicts_need_replace_and_keep_copy(tmp_path):
    data = tmp_path / "data"
    files = make_data(data)
    archive = tmp_path / "r.tar.gz"
    create(data, archive, log=lambda _: None)
    (data / "reviews/s1.json").write_text('{"cambiado": true}', encoding="utf-8")
    (data / "nuevo.json").write_text("{}", encoding="utf-8")
    before = snapshot(data)
    with pytest.raises(BackupError, match="--replace"):
        restore(archive, data, log=lambda _: None)
    assert snapshot(data) == before
    out = restore(archive, data, replace=True, log=lambda _: None)
    assert out["replaced"] == 1
    assert (data / "reviews/s1.json").read_text() == files["reviews/s1.json"]
    assert (data / "nuevo.json").exists()  # nunca borra lo que no está en el respaldo
    aside = data / out["previous_copy"].rsplit("/", 1)[1]
    assert (aside / "reviews/s1.json").read_text() == '{"cambiado": true}'
    # un segundo respaldo no se lleva la copia apartada
    assert not any(f["path"].startswith(".antes-") for f in plan(data)["files"])


def test_restore_same_content_is_not_a_conflict(tmp_path):
    data = tmp_path / "data"
    make_data(data)
    archive = tmp_path / "r.tar.gz"
    create(data, archive, log=lambda _: None)
    assert restore(archive, data, log=lambda _: None)["replaced"] == 0


def rewrite(archive, change):
    """Rehace el tar.gz aplicando change(nombre, bytes) -> bytes | None, sin tocar el .sha256."""
    with tarfile.open(archive) as tar:
        members = [(m, tar.extractfile(m).read()) for m in tar.getmembers()]
    with tarfile.open(archive, "w:gz") as tar:
        for member, raw in members:
            raw = change(member.name, raw)
            if raw is None:
                continue
            member.size = len(raw)
            tar.addfile(member, io.BytesIO(raw))


@pytest.mark.parametrize("damage, message", [
    (lambda n, r: b'{"otro": 1}' if n == "data/reviews/s1.json" else r, "SHA-256"),
    (lambda n, r: None if n == "data/inventory.json" else r, "falta data|falta inventory"),
    (lambda n, r: None if n == "manifest.json" else r, "manifest"),
])
def test_restore_detects_damage(tmp_path, damage, message):
    data = tmp_path / "data"
    make_data(data)
    archive = tmp_path / "r.tar.gz"
    create(data, archive, log=lambda _: None)
    (tmp_path / "r.tar.gz.sha256").unlink()
    rewrite(archive, damage)
    target = tmp_path / "destino"
    with pytest.raises(BackupError, match=message):
        restore(archive, target, log=lambda _: None)
    assert not target.exists() or not any(target.rglob("*.json"))


def test_sidecar_detects_corrupted_archive(tmp_path):
    data = tmp_path / "data"
    make_data(data)
    archive = tmp_path / "r.tar.gz"
    create(data, archive, log=lambda _: None)
    raw = bytearray(archive.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    archive.write_bytes(bytes(raw))
    with pytest.raises(BackupError, match="dañado"):
        restore(archive, tmp_path / "destino", dry_run=True, log=lambda _: None)


@pytest.mark.parametrize("name", ["data/../fuera.json", "/etc/x.json", "fuera.json", "data/.restaurando-1/x.json"])
def test_restore_rejects_unsafe_paths(tmp_path, name):
    archive = tmp_path / "malo.tar.gz"
    manifest = json.dumps({"format": "obra-respaldo", "version": 1, "created_at": "x", "files": [],
                           "total_bytes": 0}).encode()
    with tarfile.open(archive, "w:gz") as tar:
        for member_name, raw in ((name, b"{}"), ("manifest.json", manifest)):
            info = tarfile.TarInfo(member_name)
            info.size = len(raw)
            tar.addfile(info, io.BytesIO(raw))
    target = tmp_path / "destino"
    with pytest.raises(BackupError, match="no permitida"):
        restore(archive, target, log=lambda _: None)
    assert not (tmp_path / "fuera.json").exists()


def test_restore_rejects_links(tmp_path):
    archive = tmp_path / "enlace.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        info = tarfile.TarInfo("data/enlace.json")
        info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
        tar.addfile(info)
    with pytest.raises(BackupError, match="archivo normal"):
        restore(archive, tmp_path / "destino", log=lambda _: None)


def test_cli_round_trip_uses_config_output_dir(tmp_path):
    data = tmp_path / "results"
    files = make_data(data)
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"images_root": None, "output_dir": "results", "source_type": "drive_public"}))
    run = lambda *a: subprocess.run([sys.executable, "-m", "obra.cli", "--config", str(config), *a],
                                    capture_output=True, text=True, cwd=tmp_path)
    first = run("backup", "--output", str(tmp_path / "respaldos"), "--dry-run")
    assert first.returncode == 0, first.stderr
    assert "sin comprimir" in first.stderr and not (tmp_path / "respaldos").exists()
    made = run("backup", "--output", str(tmp_path / "respaldos"))
    assert made.returncode == 0, made.stderr
    archive = json.loads(made.stdout)["archive"]
    check = run("restore", archive, "--data", str(tmp_path / "nuevo"), "--dry-run")
    assert check.returncode == 0 and json.loads(check.stdout)["verified"]
    done = run("restore", archive, "--data", str(tmp_path / "nuevo"))
    assert done.returncode == 0, done.stderr
    assert snapshot(tmp_path / "nuevo") == {rel: text.encode() for rel, text in files.items()}
    again = run("restore", archive)  # sobre los mismos datos: nada distinto, nada que reemplazar
    assert again.returncode == 0 and json.loads(again.stdout)["replaced"] == 0


def test_app_shows_same_state_after_wiping_and_restoring(tmp_path):
    """Ida y vuelta real: inventario, muestra, revisión y detecciones; se borra todo y se restaura."""
    import shutil

    from fastapi.testclient import TestClient
    from PIL import Image

    from obra.analysis import prepare_sample
    from obra.api import create_app
    from obra.inventory import scan
    from obra.storage import read_json, settings, write_json

    root = tmp_path / "fotos" / "camara"
    root.mkdir(parents=True)
    for i, name in enumerate(["20260101_080000", "20260101_120000", "20260102_100000"]):
        Image.new("RGB", (64, 48), (40 + i * 60, 120, 60)).save(root / f"{name}.jpg")
    path = tmp_path / "config.json"
    write_json(path, {"images_root": str(root.parent), "output_dir": "results", "obra_name": "Obra de prueba",
                      "detection_filters": {"views": [{"id": "v1", "label": "Vista 1", "zones": []}]}})
    c = settings(path, True)
    scan(c)
    sample = prepare_sample(c, 12)
    review_path = c["out"] / "reviews" / f"{sample['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["vagoneta", "draga"]
    write_json(review_path, review)
    write_json(c["out"] / "run.json", {
        "signature": "fixture", "sample_id": sample["id"],
        "parameters": {"classes": ["draga", "vagoneta"], "confidence": .25, "weights_name": "fixture.pt"},
        "images": {e["id"]: {"boxes": [{"id": "0", "class": "draga", "score": .9, "box": [.1, .1, .5, .5]}]}
                   for e in sample["entries"]}})

    def views():
        client = TestClient(create_app(path))
        first = sample["entries"][0]["id"]
        assert client.get(f"/api/images/{first}/preview").status_code == 200  # crea previews/*.jpg
        return [client.get(url).json() for url in ("/api/state", "/api/timeline")]

    before = views()
    assert any(p.suffix == ".jpg" for p in (c["out"] / "previews").iterdir())
    made = create(c["out"], tmp_path / "respaldos", log=lambda _: None)
    with tarfile.open(made["archive"]) as tar:
        assert not any(n.endswith(".jpg") for n in tar.getnames())  # sin fotos ni vistas previas
    shutil.rmtree(c["out"])
    restore(made["archive"], c["out"], log=lambda _: None)
    assert views() == before
