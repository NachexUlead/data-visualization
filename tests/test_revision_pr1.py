"""Errores encontrados al revisar el PR 1 (2-dic-2026): cada prueba falla sin su arreglo."""
import pytest

from obra.storage import read_json, write_json
from test_unit_detail import detail_box, workspace
from test_unit_tracks import A, B, members, tracks_workspace


def test_skipping_a_photo_does_not_join_a_new_machine_to_a_stay_that_moved_on(tmp_path):
    from obra.unit_tracks import compute

    x, y, z = [.40, .40, .60, .80], [.60, .40, .80, .80], [.80, .40, 1.0, .80]
    c, e = tracks_workspace(tmp_path, {
        "20260310_080000.jpg": [x],   # draga A en X
        "20260310_080500.jpg": [y],   # A se mueve a Y
        "20260310_081000.jpg": [z],   # A sigue a Z
        "20260310_081500.jpg": [x],   # llega otra draga a X: no puede continuar la A de Y (ya siguió a Z)
    })
    value = compute(c)
    ids = {name: e[name]["id"] for name in e}
    stay = next(t for t in value["tracks"] if (ids["20260310_080000.jpg"], "0") in members(t))
    assert (ids["20260310_081000.jpg"], "0") in members(stay)
    assert (ids["20260310_081500.jpg"], "0") not in members(stay)


def test_mixed_search_skips_candidates_without_color_or_shape(tmp_path):
    from obra.reid import COLOR_INDEX, build_color_index, similar_photos

    c, e = tracks_workspace(tmp_path, {"20260310_080000.jpg": [A], "20260311_080000.jpg": [A], "20260312_080000.jpg": [B]})
    build_color_index(c)
    index = read_json(c["out"] / COLOR_INDEX)
    index["colors"].pop(e["20260312_080000.jpg"]["id"])  # caja sin firma (p. ej. demasiado chica)
    write_json(c["out"] / COLOR_INDEX, index)
    result = similar_photos(c, e["20260310_080000.jpg"]["id"], "0", "mixto")  # antes: TypeError → 500
    assert [m["image_id"] for m in result["matches"]] == [e["20260311_080000.jpg"]["id"]]


def test_one_unreadable_photo_does_not_leave_the_collection_without_colors(tmp_path):
    from obra.reid import build_color_index

    c, e = tracks_workspace(tmp_path, {"20260310_080000.jpg": [A], "20260311_080000.jpg": [A]})
    broken = tmp_path / "source" / e["20260311_080000.jpg"]["path"]
    broken.write_bytes(b"cambiada despues de la deteccion")
    value = build_color_index(c)
    assert value["images"] == 1 and value["skipped_images"] == 1


def test_stays_cached_without_colors_are_redone_when_colors_exist(tmp_path):
    from obra.reid import _tracks, build_color_index, gallery
    from obra.unit_tracks import compute

    c, e = tracks_workspace(tmp_path, {"20260310_080000.jpg": [A], "20260310_080500.jpg": [A]})
    assert compute(c)["color_signatures"] is False
    build_color_index(c)
    run, _ = gallery(c)
    _tracks(c, run, read_json(c["out"] / "reid-colors.json")["colors"])
    assert read_json(c["out"] / "unit-tracks.json")["color_signatures"] is True


def test_a_detection_cannot_be_confirmed_as_two_units(tmp_path):
    from obra.unit_detail import confirm

    c, e = workspace(tmp_path)
    query, same = e["20260310_080000.jpg"], e["20260312_090000.jpg"]
    confirm(c, query["id"], "0", [{"image_id": same["id"], "detection_id": "0"}], "DRAGA-42", "Número 42")
    with pytest.raises(ValueError, match="DRAGA-42"):
        confirm(c, same["id"], "0", [], "DRAGA-17", "Otro número")
    # Misma unidad otra vez sí se puede (agrega evidencia).
    assert confirm(c, same["id"], "0", [], "DRAGA-42", "Calcomanía")["members"] == 2


def test_confirming_after_a_new_detection_keeps_the_old_reviews(tmp_path):
    from obra.unit_detail import confirm

    c, e = workspace(tmp_path)
    old = {"sample_id": "otra", "signature": "corrida-vieja", "groups": [
        {"status": "confirmed", "unit_id": "VIEJA", "evidence": "revisada a mano", "members": []}]}
    write_json(c["out"] / "reid-review.json", old)
    confirm(c, e["20260310_080000.jpg"]["id"], "0", [], "DRAGA-42", "Número 42")
    backups = list(c["out"].glob("reid-review.anterior-*.json"))
    assert len(backups) == 1 and read_json(backups[0]) == old
    assert [g["unit_id"] for g in read_json(c["out"] / "reid-review.json")["groups"]] == ["DRAGA-42"]
