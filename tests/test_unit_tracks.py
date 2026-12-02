"""Seguimiento foto a foto: une la misma draga en fotos seguidas y no mezcla dos máquinas."""
from PIL import Image

from obra.inventory import scan
from obra.storage import read_json, settings, write_json
from test_pipeline import reviewed


def tracks_workspace(tmp_path, boxes_by_name, review_group=None):
    root = tmp_path / "source" / "cam1"
    root.mkdir(parents=True)
    for index, name in enumerate(boxes_by_name):
        Image.new("RGB", (64, 48), (120, 100, 70 + 10 * index)).save(root / name)  # contenido distinto
    path = tmp_path / "config.json"
    write_json(path, {"images_root": str(tmp_path / "source"), "output_dir": "results",
                      "capture_timezone": "America/Costa_Rica", "gap_minutes": 120,
                      "unit_tracks": {"max_gap_minutes": 20}})
    c = settings(path, True)
    scan(c)
    sample = reviewed(c)
    review_path = c["out"] / "reviews" / f"{sample['id']}.json"
    review = read_json(review_path)
    review["target_classes"] = ["draga"]
    write_json(review_path, review)
    entries = {e["path"].split("/")[-1]: e for e in read_json(c["out"] / "inventory.json")["entries"]}
    images = {}
    for name, boxes in boxes_by_name.items():
        e = entries[name]
        images[e["id"]] = {"source_sha256": e["sha256"],
                           "boxes": [{"id": str(i), "class": "draga", "box": b} for i, b in enumerate(boxes)]}
    write_json(c["out"] / "run.json", {"sample_id": sample["id"], "signature": "tracks-fixture",
                                       "parameters": {"classes": ["draga"]}, "images": images})
    return c, entries


A = [.10, .40, .40, .80]
B = [.60, .40, .90, .80]


def members(track):
    return [(m["image_id"], m["detection_id"]) for m in track["members"]]


def test_same_machine_in_consecutive_photos_forms_one_stay(tmp_path):
    from obra.unit_tracks import compute

    c, e = tracks_workspace(tmp_path, {
        "20260310_080000.jpg": [A, B],
        "20260310_080500.jpg": [[.12, .38, .45, .80], B],   # A gira la pluma: la caja cambia
        "20260310_081000.jpg": [B],                          # A no se detectó en esta foto
        "20260310_081500.jpg": [[.14, .40, .44, .80], B],    # se retoma saltando una foto
        "20260310_120000.jpg": [A],                          # hueco de casi 4 h: otra estancia
    })
    value = compute(c)
    assert value["summary"]["tracks"] == 2
    ids = {name: e[name]["id"] for name in e}
    a_track = next(t for t in value["tracks"] if (ids["20260310_080000.jpg"], "0") in members(t))
    b_track = next(t for t in value["tracks"] if (ids["20260310_080000.jpg"], "1") in members(t))
    assert set(members(b_track)) == {(ids["20260310_080000.jpg"], "1"), (ids["20260310_080500.jpg"], "1"),
                                     (ids["20260310_081000.jpg"], "0"), (ids["20260310_081500.jpg"], "1")}
    assert set(members(a_track)) == {(ids["20260310_080000.jpg"], "0"), (ids["20260310_080500.jpg"], "0"),
                                     (ids["20260310_081500.jpg"], "0")}
    assert all((ids["20260310_120000.jpg"], "0") not in members(t) for t in value["tracks"])
    assert "cámara cam1" in a_track["evidence"]
    assert read_json(c["out"] / "unit-tracks.json")["summary"] == value["summary"]


def test_two_machines_side_by_side_are_not_mixed(tmp_path):
    from obra.unit_tracks import compute

    left, right = [.30, .40, .50, .80], [.42, .40, .62, .80]
    middle = [.36, .40, .56, .80]  # una sola caja justo entre las dos: ¿cuál de las dos es?
    c, e = tracks_workspace(tmp_path, {"20260310_080000.jpg": [left, right], "20260310_080500.jpg": [middle]})
    value = compute(c)
    assert value["summary"]["tracks"] == 0 and value["summary"]["ambiguous_steps"] >= 1


def test_search_shows_tracked_photos_as_same_unit(tmp_path):
    from obra.reid import METHOD, similar_photos

    c, e = tracks_workspace(tmp_path, {
        "20260310_080000.jpg": [A], "20260310_080500.jpg": [A], "20260310_081000.jpg": [A],
        "20260311_080000.jpg": [A], "20260311_090000.jpg": [B]})
    sample = read_json(c["out"] / "sample.json")
    context = {"sample_id": sample["id"], "signature": "tracks-fixture"}
    write_json(c["out"] / "reid-index.json", {**context, "method": METHOD, "vectors": {
        v["id"]: {"0": [1.0, 0.0]} for v in e.values()}})
    query = e["20260310_080000.jpg"]
    result = similar_photos(c, query["id"], "0", "forma")["matches"]
    status = {m["path"].split("/")[-1]: m["status"] for m in result}
    assert status["20260310_080500.jpg"] == status["20260310_081000.jpg"] == "tracked"
    assert status["20260311_080000.jpg"] == "similar"  # otro día: solo parecido, no seguido
    assert [m["status"] for m in result][:2] == ["tracked", "tracked"]
    assert all(m["unit_id"] is None for m in result)


def test_machine_missed_for_several_photos_rejoins_its_stay(tmp_path):
    from obra.unit_tracks import compute

    c, e = tracks_workspace(tmp_path, {
        "20260310_080000.jpg": [A], "20260310_080500.jpg": [A],
        "20260310_081000.jpg": [], "20260310_081500.jpg": [], "20260310_082000.jpg": [],  # un camión la tapa
        "20260310_082500.jpg": [[.11, .41, .41, .80]], "20260310_083000.jpg": [A]})
    value = compute(c)
    assert value["summary"]["tracks"] == 1 and value["summary"]["reappear_links"] == 1
    assert value["tracks"][0]["photos"] == 4


def test_no_rejoin_if_another_machine_took_the_spot(tmp_path):
    from obra.unit_tracks import compute

    c2, e2 = tracks_workspace(tmp_path, {
        "20260310_080000.jpg": [A], "20260310_080500.jpg": [A],
        "20260310_081000.jpg": [], "20260310_081500.jpg": [[.12, .40, .42, .80]], "20260310_082000.jpg": [],
        "20260310_082500.jpg": [A], "20260310_083000.jpg": [A]})
    value = compute(c2)
    # Una detección suelta en medio ocupa el sitio: no se puede saber cuál siguió, no se une a ciegas.
    assert value["summary"]["reappear_links"] == 0


def test_duplicate_box_on_same_machine_does_not_cut_the_stay(tmp_path):
    from obra.unit_tracks import compute

    inner = [.15, .45, .35, .75]
    c, e = tracks_workspace(tmp_path, {
        "20260310_080000.jpg": [A], "20260310_080500.jpg": [A, inner], "20260310_081000.jpg": [A]})
    value = compute(c)
    assert value["summary"]["tracks"] == 1 and value["summary"]["duplicate_boxes"] == 1
    assert len(value["tracks"][0]["members"]) == 4
