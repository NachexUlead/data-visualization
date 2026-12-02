"""Informe semanal por obra con la obra sintética de tests/weekly_report_fixture.py."""
import json
import subprocess
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from obra.api import create_app
from obra.storage import settings, write_json
from obra.weekly_report import hour_range, parse_week, public, render_html, weekly_report

from weekly_report_fixture import make

LATER = datetime(2026, 1, 20, 9, tzinfo=ZoneInfo("America/Costa_Rica"))


@pytest.fixture
def obra(tmp_path):
    return make(tmp_path)


def test_parse_week_accepts_iso_week_or_any_day():
    assert parse_week("2026-W03") == date(2026, 1, 12)
    assert parse_week("2026-01-15") == date(2026, 1, 12)
    assert parse_week("2026-01-18") == date(2026, 1, 12)
    assert parse_week(None) is None
    with pytest.raises(ValueError):
        parse_week("semana 3")


def test_week_summary_joins_timeline_daily_report_and_work_state(obra):
    v = weekly_report(settings(obra), "2026-W03", now=LATER)
    assert (v["week"], v["date_from"], v["date_to"]) == ("2026-W03", "2026-01-12", "2026-01-18")
    assert [d["weekday"] for d in v["days"]][:2] == ["lunes", "martes"]
    s = v["summary"]
    assert s["draga_days"] == 5 and s["vagoneta_days"] == 2
    assert s["max_dragas"] == 2 and s["max_vagonetas"] == 2
    assert s["photos_received"] == 7 * 24 - 10 and s["photos_expected"] == 7 * 24
    work = s["draga_work_hours"]
    assert work["trabajando"] > work["parada"] > 0
    assert sum(work.values()) == pytest.approx(s["draga_hours"], abs=.05)
    # El miércoles la cámara se cae de 10:00 a 15:00: una sola alerta de cámara en la semana.
    assert s["camera_down_alerts"] == 1
    assert [a["date"] for a in v["alerts"]] == ["2026-01-14"]
    assert v["days"][2]["hours"][12] is None and v["days"][2]["hours"][9] is not None
    # Semana anterior para comparar, y navegación entre semanas con fotos.
    assert v["previous_week"]["week"] == "2026-W02"
    assert v["previous_week"]["draga_hours"] < s["draga_hours"]
    assert v["navigation"] == {"weeks": ["2026-W02", "2026-W03"], "previous": "2026-W02", "next": None}
    assert v["heatmap"]["available"] and v["heatmap"]["summary"]["processed_photos"] == s["photos_processed"]


def test_default_week_is_the_latest_with_photos_and_first_week_has_no_comparison(obra):
    c = settings(obra)
    assert weekly_report(c, now=LATER, with_heatmap=False)["week"] == "2026-W03"
    first = weekly_report(c, "2026-01-07", now=LATER, with_heatmap=False)
    assert first["week"] == "2026-W02" and first["previous_week"] is None
    assert first["navigation"]["previous"] is None and first["navigation"]["next"] == "2026-W03"


def test_html_is_self_contained_printable_and_states_limits(obra):
    v = weekly_report(settings(obra), "2026-W03", now=LATER)
    page = render_html(v)
    assert page.startswith("<!doctype html>") and 'lang="es"' in page
    assert "@media print" in page and "window.print()" in page
    assert "data:image/jpeg;base64," in page
    assert "http://" not in page and "https://" not in page  # nada se carga de fuera
    for text in ("Línea de tiempo de la semana", "Día por día", "Alertas de cámara", "Límites de este informe",
                 "No dice qué máquina es", "Draga trabajando", "Cámara caída", "+16,5 h frente a la semana anterior"):
        assert text in page, text
    # El archivo guardado por el comando no lleva botones de navegación.
    assert "Semana anterior" not in render_html(v, links=False)
    # Solo se dibujan las horas con fotos o de luz: 06:00 a 18:00 en esta obra.
    assert hour_range(v) == (6, 18)


def test_without_work_state_or_detection_nothing_is_invented(tmp_path):
    path = make(tmp_path, work_state=False)
    v = weekly_report(settings(path), "2026-W03", now=LATER, with_heatmap=False)
    assert v["summary"]["draga_work_hours"] is None
    assert "obra work-state" in render_html(v)
    (settings(path)["out"] / "run.json").unlink()
    v = weekly_report(settings(path), "2026-W03", now=LATER)
    assert not v["detection_available"] and v["classes"] == []
    assert v["summary"]["draga_hours"] == 0 and not v["heatmap"]["available"]
    assert "todavía no tiene detección" in render_html(v)


def test_obra_without_dated_photos_says_so(tmp_path):
    path = tmp_path / "config.json"
    write_json(path, {"images_root": None, "output_dir": "salida"})
    with pytest.raises(ValueError, match="no tiene fotos con fecha"):
        weekly_report(settings(path))


def test_api_routes_on_both_collections(obra):
    client = TestClient(create_app(obra, pilot_config=obra))
    for prefix in ("", "/maquinaria"):
        data = client.get(f"{prefix}/api/weekly-report", params={"week": "2026-W03"})
        assert data.status_code == 200
        body = data.json()
        assert body["week"] == "2026-W03" and body["heatmap"] is None
        page = client.get(f"{prefix}/api/weekly-report.html", params={"week": "2026-01-14"})
        assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
        assert "Obra de ejemplo" in page.text and "default-src 'none'" in page.headers["content-security-policy"]
    saved = client.get("/api/weekly-report.html", params={"week": "2026-W03", "download": "true"})
    assert 'filename="informe-semanal-obra-de-ejemplo-2026-W03.html"' in saved.headers["content-disposition"]
    assert client.get("/api/weekly-report", params={"week": "nada"}).status_code == 409


def test_public_json_drops_embedded_image(obra):
    v = weekly_report(settings(obra), "2026-W03", now=LATER)
    assert "jpeg_base64" in v["heatmap"] and "jpeg_base64" not in public(v)["heatmap"]
    json.dumps(public(v))


def test_cli_writes_html_and_json_per_week(obra, tmp_path):
    out = tmp_path / "informes"
    result = subprocess.run([sys.executable, "-m", "obra.cli", "--config", str(obra), "weekly-report",
                             "--all-weeks", "--output", str(out)], capture_output=True, text=True, check=True)
    value = json.loads(result.stdout)
    assert [r["week"] for r in value["reports"]] == ["2026-W02", "2026-W03"]
    names = sorted(p.name for p in out.iterdir())
    assert names == ["informe-semanal-obra-de-ejemplo-2026-W02.html", "informe-semanal-obra-de-ejemplo-2026-W02.json",
                     "informe-semanal-obra-de-ejemplo-2026-W03.html", "informe-semanal-obra-de-ejemplo-2026-W03.json"]
    one = subprocess.run([sys.executable, "-m", "obra.cli", "--config", str(obra), "weekly-report"],
                         capture_output=True, text=True, check=True)
    assert json.loads(one.stdout)["reports"][0]["week"] == "2026-W03"
