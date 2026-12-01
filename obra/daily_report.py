"""Resumen diario por obra: maquinaria, fotos recibidas y alertas de cámara.

Solo lee el inventario y la detección activa ya guardados (vía `activity_for`).
No ejecuta el detector, no identifica unidades y no envía nada fuera del equipo.

Configuración opcional, en la clave `daily_report` del JSON de la obra:

    "daily_report": {
        "obra_name": "Proeri",
        "daylight": [6, 18],            # horas de luz, inicio incluido y fin excluido
        "photo_interval_minutes": 30,   # cada cuánto toma foto cada cámara
        "expected_photos_per_day": null,# alternativa: fotos de día esperadas por cámara
        "camera_down_hours": 3,         # alerta si una cámara pasa más de N h sin fotos de día
        "low_coverage": 0.5             # alerta si llega menos de esta fracción de lo esperado
    }

Si no hay intervalo ni total configurado, el intervalo se estima con la mediana de
los huecos entre fotos consecutivas de una misma cámara y el informe lo marca como
estimado.
"""
import csv
import io
from collections import defaultdict
from datetime import date as Date, datetime, timedelta
from statistics import median
from zoneinfo import ZoneInfo

DEFAULTS = {"daylight": [6, 18], "photo_interval_minutes": None, "expected_photos_per_day": None,
            "camera_down_hours": 3, "low_coverage": .5, "obra_name": None}

ALERT_TEXT = {
    "camara_caida": "Cámara caída",
    "sin_fotos": "Sin fotos de día",
    "pocas_fotos": "Pocas fotos",
    "sin_procesar": "Fotos sin procesar",
    "camara_movida": "Cámara movida",
}

MOVED_KINDS = {"otra_escena": "otra escena", "desplazada": "encuadre corrido",
               "techo_o_alero": "apunta al techo, alero o cielo", "encuadre": "encuadre distinto a las vecinas"}


def _options(c, camera_down_hours=None):
    o = {**DEFAULTS, **(c.get("daily_report") or {})}
    if camera_down_hours is not None:
        o["camera_down_hours"] = camera_down_hours
    start, end = o["daylight"]
    if not (isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= 24):
        raise ValueError("daylight debe ser [inicio, fin] en horas enteras, 0 ≤ inicio < fin ≤ 24.")
    if not 0 < float(o["camera_down_hours"]) <= 24:
        raise ValueError("camera_down_hours debe estar entre 0 y 24.")
    if o["photo_interval_minutes"] is not None and not 1 <= o["photo_interval_minutes"] <= 1440:
        raise ValueError("photo_interval_minutes debe estar entre 1 y 1440.")
    if o["expected_photos_per_day"] is not None and o["expected_photos_per_day"] < 0:
        raise ValueError("expected_photos_per_day no puede ser negativo.")
    if not 0 <= o["low_coverage"] <= 1:
        raise ValueError("low_coverage debe estar entre 0 y 1.")
    return o


def obra_name(c, inventory):
    configured = (c.get("daily_report") or {}).get("obra_name") or c.get("obra_name")
    if configured:
        return configured
    if inventory.get("source_name"):
        return inventory["source_name"]
    if c.get("root"):
        return c["root"].name
    return c["out"].name


def _parse_day(value, name):
    if value is None:
        return None
    try:
        return Date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} debe tener formato AAAA-MM-DD.") from exc


def _hhmm(moment):
    return moment.strftime("%H:%M")


def _estimated_interval(timed_by_camera):
    gaps = []
    for photos in timed_by_camera.values():
        for a, b in zip(photos, photos[1:]):
            if a.date() == b.date():
                seconds = (b - a).total_seconds()
                if seconds > 0:
                    gaps.append(seconds / 60)
    return round(median(gaps)) if len(gaps) >= 3 else None


def _camera_gaps(moments, window_start, window_end):
    """Huecos de luz sin fotos: desde el inicio de la ventana, entre fotos y hasta el fin."""
    points = [window_start] + [m for m in moments if window_start <= m < window_end] + [window_end]
    return [(a, b) for a, b in zip(points, points[1:]) if b > a]


def daily_report(c, date_from=None, date_to=None, camera_down_hours=None, now=None, include_filtered=False):
    from .activity import activity_for
    from .analysis import inventory as read_inventory
    from .quality import moved_photos

    o = _options(c, camera_down_hours)
    first_asked, last_asked = _parse_day(date_from, "date_from"), _parse_day(date_to, "date_to")
    if first_asked and last_asked and first_asked > last_asked:
        raise ValueError("date_from no puede ser posterior a date_to.")
    inv = read_inventory(c)
    zone = ZoneInfo(inv.get("capture_timezone_assumed") or c["capture_timezone"])
    now = (now or datetime.now(zone)).astimezone(zone)
    # Same counting as the machinery timeline: boxes discarded by detection_filters are left out by default.
    activity = activity_for(c, include_filtered=include_filtered)
    activity_days = {row["date"]: row for row in activity["days"]}

    photos_by_day = defaultdict(int)
    timed_by_camera = defaultdict(list)
    for entry in inv.get("entries", []):
        if entry.get("captured_date"):
            photos_by_day[entry["captured_date"]] += 1
        if entry.get("captured_at"):
            try:
                moment = datetime.fromisoformat(entry["captured_at"]).astimezone(zone)
            except ValueError:
                continue
            timed_by_camera[entry.get("folder_hint") or "."].append(moment)
    for photos in timed_by_camera.values():
        photos.sort()
    cameras = sorted(timed_by_camera)

    # Cámara movida o apuntando al techo, según `obra quality` (comparación con la referencia del tramo).
    quality_available = (c["out"] / "quality.json").exists()
    moved_by_day = defaultdict(list)
    photos_by_camera_day = defaultdict(int)
    for entry in inv.get("entries", []):
        if not entry.get("captured_at"):
            continue
        try:
            moment = datetime.fromisoformat(entry["captured_at"]).astimezone(zone)
        except ValueError:
            continue
        photos_by_camera_day[(entry.get("folder_hint") or ".", moment.date().isoformat())] += 1
    by_id = {e["id"]: e for e in inv.get("entries", [])}
    for entry_id, info in moved_photos(c, inv.get("entries", [])).items() if quality_available else ():
        entry = by_id[entry_id]
        try:
            moment = datetime.fromisoformat(entry["captured_at"]).astimezone(zone)
        except (TypeError, ValueError, KeyError):
            continue
        moved_by_day[(entry.get("folder_hint") or ".", moment.date().isoformat())].append((moment, info))

    start_h, end_h = o["daylight"]
    daylight_minutes = (end_h - start_h) * 60
    interval, interval_source = o["photo_interval_minutes"], "configurado"
    if o["expected_photos_per_day"] is not None:
        expected_per_camera, interval_source = int(o["expected_photos_per_day"]), "configurado"
        interval = None
    else:
        if interval is None:
            interval, interval_source = _estimated_interval(timed_by_camera), "estimado"
        expected_per_camera = daylight_minutes // interval if interval else None

    known_days = sorted(photos_by_day)
    if not known_days and not (first_asked and last_asked):
        days = []
    else:
        first = first_asked or Date.fromisoformat(known_days[0])
        last = last_asked or Date.fromisoformat(known_days[-1])
        days = [first + timedelta(days=i) for i in range((last - first).days + 1)]

    limit = float(o["camera_down_hours"]) * 3600
    rows = []
    for day in days:
        key = day.isoformat()
        window_start = datetime(day.year, day.month, day.day, start_h, tzinfo=zone)
        window_end = window_start + timedelta(minutes=daylight_minutes)
        partial = window_start <= now < window_end
        if now < window_start:
            continue  # Día futuro: todavía no puede faltar nada.
        window_end = min(window_end, now)
        daylight_photos, longest, alerts, per_camera = 0, 0.0, [], []
        for camera in cameras:
            moments = [m for m in timed_by_camera[camera] if m.date() == day]
            lit = [m for m in moments if window_start <= m < window_end]
            daylight_photos += len(lit)
            gaps = _camera_gaps(lit, window_start, window_end)
            worst = max(gaps, key=lambda g: g[1] - g[0], default=None)
            worst_seconds = (worst[1] - worst[0]).total_seconds() if worst else 0
            longest = max(longest, worst_seconds)
            per_camera.append({"camera": camera, "daylight_photos": len(lit),
                               "longest_gap_hours": round(worst_seconds / 3600, 2),
                               "longest_gap": [_hhmm(worst[0]), _hhmm(worst[1])] if worst else None})
            if not lit:
                alerts.append({"type": "sin_fotos", "camera": camera,
                               "detail": f"{camera}: ninguna foto entre {_hhmm(window_start)} y {_hhmm(window_end)}."})
                continue
            for a, b in gaps:
                if (b - a).total_seconds() > limit:
                    alerts.append({"type": "camara_caida", "camera": camera, "from": _hhmm(a), "to": _hhmm(b),
                                   "hours": round((b - a).total_seconds() / 3600, 2),
                                   "detail": f"{camera}: sin fotos de {_hhmm(a)} a {_hhmm(b)}"
                                             f" ({_decimal((b - a).total_seconds() / 3600, 1)} h)."})
        for camera in cameras:
            moved = sorted(moved_by_day.get((camera, key), []), key=lambda m: m[0])
            if not moved:
                continue
            kinds = sorted({MOVED_KINDS.get(i["kind"], i["kind"] or "encuadre") for _, i in moved})
            total = photos_by_camera_day[(camera, key)]
            first, last = _hhmm(moved[0][0]), _hhmm(moved[-1][0])
            when = f"a las {first}" if len(moved) == 1 else f"de {first} a {last}"
            alerts.append({"type": "camara_movida", "camera": camera, "photos": len(moved), "of": total,
                           "from": first, "to": last, "kinds": kinds,
                           "tramo": moved[0][1].get("tramo"),
                           "detail": f"{camera}: {len(moved)} de {total} fotos no coinciden con la vista de referencia"
                                     f" ({', '.join(kinds)}), {when}."})
        expected = None
        if expected_per_camera is not None:
            elapsed = (window_end - window_start).total_seconds() / 60
            share = elapsed / daylight_minutes if partial else 1
            expected = int(expected_per_camera * share) * len(cameras)
        coverage = round(daylight_photos / expected, 3) if expected else None
        if coverage is not None and coverage < o["low_coverage"] and daylight_photos:
            alerts.append({"type": "pocas_fotos", "detail": f"Llegaron {daylight_photos} de {expected} fotos de día esperadas."})

        act = activity_days.get(key)
        machines = {}
        for name in activity["classes"]:
            k = act["by_class"][name] if act else None
            machines[name] = {"approx_hours": k["approx_hours"] if k else 0.0,
                              "max_simultaneous": k["max_simultaneous"] if k else 0,
                              "photos": k["photos"] if k else 0,
                              "first_seen": k["first_seen"] if k else None,
                              "last_seen": k["last_seen"] if k else None,
                              "work_hours": (k.get("work") or {}).get("hours") if k else None}
        processed = act["processed"] if act else 0
        received = photos_by_day.get(key, 0)
        if activity["detection_available"] and received > processed:
            alerts.append({"type": "sin_procesar", "detail": f"{received - processed} de {received} fotos sin detección;"
                                                             " las horas de maquinaria pueden quedarse cortas."})
        rows.append({"date": key, "partial_day": partial, "photos_received": received,
                     "daylight_photos": daylight_photos, "photos_expected": expected, "coverage": coverage,
                     "photos_processed": processed, "longest_gap_hours": round(longest / 3600, 2),
                     "machines": machines, "cameras": per_camera, "alerts": alerts})

    return {
        "obra": obra_name(c, inv),
        "generated_at": now.isoformat(timespec="minutes"),
        "classes": activity["classes"],
        "detection_available": activity["detection_available"],
        "parameters": {
            "daylight": [start_h, end_h], "camera_down_hours": float(o["camera_down_hours"]),
            "photo_interval_minutes": interval, "expected_per_camera": expected_per_camera,
            "expected_source": interval_source if expected_per_camera is not None else None,
            "cameras": cameras, "timezone": str(zone), "min_score": activity["parameters"]["min_score"],
            "gap_minutes": activity["parameters"]["gap_minutes"],
            "weights_name": activity["parameters"]["weights_name"],
            "include_filtered": bool(include_filtered), "filters": activity.get("filters"),
            "quality_available": quality_available,
            "work_state": activity.get("work_state"),
            "date_from": days[0].isoformat() if days else None, "date_to": days[-1].isoformat() if days else None,
        },
        "summary": {
            "days": len(rows),
            "days_with_alerts": sum(1 for r in rows if any(a["type"] != "sin_procesar" for a in r["alerts"])),
            "camera_down_alerts": sum(1 for r in rows for a in r["alerts"] if a["type"] in {"camara_caida", "sin_fotos"}),
            "camera_moved_alerts": sum(1 for r in rows for a in r["alerts"] if a["type"] == "camara_movida"),
            "photos_received": sum(r["photos_received"] for r in rows),
            "photos_expected": sum(r["photos_expected"] for r in rows) if expected_per_camera is not None else None,
            "draga_hours": round(sum(r["machines"].get("draga", {}).get("approx_hours", 0) for r in rows), 2),
            "draga_work_hours": _work_total(rows, "draga"),
            "max_vagonetas": max((r["machines"].get("vagoneta", {}).get("max_simultaneous", 0) for r in rows), default=0),
        },
        "days": rows,
    }


def _work_total(rows, name):
    """Horas con la máquina trabajando, parada y sin dato en todo el periodo; None si no se calculó."""
    values = [r["machines"].get(name, {}).get("work_hours") for r in rows]
    if not any(values):
        return None
    return {state: round(sum((v or {}).get(state, 0) for v in values), 2) for state in ("trabajando", "parada", "sin_dato")}


def _work_cell(row, name="draga"):
    hours = row["machines"].get(name, {}).get("work_hours")
    if not hours:
        return "—"
    return f"{_decimal(hours['trabajando'], 1)} / {_decimal(hours['parada'], 1)} / {_decimal(hours['sin_dato'], 1)}"


def _decimal(value, digits=2):
    return "" if value is None else f"{value:.{digits}f}".replace(".", ",")


def _machine(row, name, field, default=""):
    value = row["machines"].get(name, {}).get(field)
    return default if value is None else value


CSV_HEADER = ["obra", "fecha", "dia_parcial", "fotos_recibidas", "fotos_de_dia", "fotos_esperadas", "cobertura_pct",
              "fotos_procesadas", "horas_draga_aprox", "max_dragas_a_la_vez", "max_vagonetas_a_la_vez",
              "mayor_hueco_horas", "camara_caida", "alertas",
              "horas_draga_trabajando", "horas_draga_parada", "horas_draga_sin_dato", "camara_movida"]


def report_csv(reports):
    """Una fila por obra y día; punto y coma y coma decimal para Excel en español."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(CSV_HEADER)
    for report in reports:
        for row in report["days"]:
            down = any(a["type"] in {"camara_caida", "sin_fotos"} for a in row["alerts"])
            writer.writerow([
                report["obra"], row["date"], "sí" if row["partial_day"] else "no", row["photos_received"],
                row["daylight_photos"], "" if row["photos_expected"] is None else row["photos_expected"],
                "" if row["coverage"] is None else _decimal(row["coverage"] * 100, 0),
                row["photos_processed"], _decimal(_machine(row, "draga", "approx_hours", None)),
                _machine(row, "draga", "max_simultaneous"), _machine(row, "vagoneta", "max_simultaneous"),
                _decimal(row["longest_gap_hours"]), "sí" if down else "no",
                " | ".join(a["detail"] for a in row["alerts"]),
                *[_decimal(((row["machines"].get("draga") or {}).get("work_hours") or {}).get(state))
                  for state in ("trabajando", "parada", "sin_dato")],
                "sí" if any(a["type"] == "camara_movida" for a in row["alerts"]) else "no",
            ])
    return "﻿" + out.getvalue()


def _cell(value):
    return "—" if value in (None, "") else str(value).replace("|", "/")


FILTER_REASONS = {"outside_zone": "fuera de zona", "passing_vehicle": "vehículo de paso", "backhoe_doubt": "dudosa (retroexcavadora)", "low_confidence": "confianza baja", "duplicate": "caja repetida", "static": "objeto fijo", "isolated": "aislada"}


def _filter_lines(p):
    """One line saying what the detection filter left out, so totals match the timeline."""
    f = p.get("filters") or {}
    if f.get("error"):
        return [f"> Filtro de detecciones con error de configuración ({f['error']}); se cuentan todas las cajas.", ""]
    if not f.get("configured"):
        return []
    if p.get("include_filtered"):
        return ["> Filtro de detecciones configurado, pero este resumen cuenta también lo filtrado.", ""]
    removed = {name: reasons for name, reasons in (f.get("removed") or {}).items() if reasons}
    if not removed:
        return ["> Filtro de detecciones activo: no descartó ninguna caja en la corrida activa.", ""]
    total = sum(sum(r.values()) for r in removed.values())
    detail = "; ".join(f"{name}: " + ", ".join(f"{n} {FILTER_REASONS.get(k, k)}" for k, n in sorted(r.items()))
                       for name, r in sorted(removed.items()))
    return [f"> Filtro de detecciones activo: se descartaron {total} cajas en toda la corrida ({detail}). "
            "Las cifras de abajo no las cuentan.", ""]


def report_markdown(reports):
    lines = []
    for report in reports:
        p, s = report["parameters"], report["summary"]
        period = (f"{p['date_from']} a {p['date_to']}" if p["date_from"] != p["date_to"] else p["date_from"]) \
            if p["date_from"] else "sin fotos con fecha"
        lines += [f"# Resumen diario — {report['obra']}", "",
                  f"Periodo: {period}. Generado: {report['generated_at']} ({p['timezone']}).", ""]
        if not report["detection_available"]:
            lines += ["> Sin detección activa: las columnas de maquinaria quedan vacías hasta procesar las fotos.", ""]
        lines += _filter_lines(p)
        expected = "sin estimar (faltan fotos con hora)" if p["expected_per_camera"] is None else (
            f"{p['expected_per_camera']} por cámara y día ({p['expected_source']}"
            + (f", una cada {p['photo_interval_minutes']} min" if p["photo_interval_minutes"] else "") + ")")
        lines += [f"- Horario de luz: {p['daylight'][0]:02d}:00 a {p['daylight'][1]:02d}:00. "
                  f"Cámaras: {len(p['cameras'])}. Fotos de día esperadas: {expected}.",
                  f"- Alerta de cámara caída: más de {_decimal(p['camera_down_hours'], 1)} h sin fotos de día.",
                  "- Cámara movida: " + (f"{s.get('camera_moved_alerts', 0)} alertas; cada foto se compara con la vista"
                                         " de referencia de su tramo (`obra quality`)."
                                         if p.get("quality_available") else
                                         "sin revisar; corre `obra quality` para comparar cada foto con la vista de su tramo."),
                  f"- Total: {s['photos_received']} fotos recibidas"
                  + (f" de {s['photos_expected']} esperadas de día" if s["photos_expected"] is not None else "")
                  + f", {_decimal(s['draga_hours'])} h aproximadas con draga, máximo {s['max_vagonetas']}"
                    " vagonetas a la vez.",
                  f"- Días con alerta: {s['days_with_alerts']} de {s['days']}."]
        work = s.get("draga_work_hours")
        ws = p.get("work_state") or {}
        if work:
            lines.append(f"- Draga trabajando / parada / sin dato: {_decimal(work['trabajando'])} h / "
                         f"{_decimal(work['parada'])} h / {_decimal(work['sin_dato'])} h (aproximado).")
        elif ws.get("note") and "draga" in report["classes"]:
            lines.append(f"- Draga trabajando o parada: {ws['note']}")
        lines.append("")
        if report["days"]:
            # La columna de trabajo solo aparece si se calculó con `obra work-state`.
            with_work = bool(s.get("draga_work_hours"))
            work_head = " Draga trabajando / parada / sin dato (h) |" if with_work else ""
            lines += ["| Fecha | Fotos (de día / esperadas) | Horas con draga |" + work_head
                      + " Vagonetas a la vez | Mayor hueco | Alertas |",
                      "| --- | --- | --- |" + (" --- |" if with_work else "") + " --- | --- | --- |"]
            for row in report["days"]:
                expected = "?" if row["photos_expected"] is None else row["photos_expected"]
                flags = sorted({ALERT_TEXT[a["type"]] for a in row["alerts"]})
                date = row["date"] + (" (en curso)" if row["partial_day"] else "")
                work_cell = f"{_work_cell(row)} | " if with_work else ""
                lines.append(f"| {date} | {row['photos_received']} ({row['daylight_photos']} / {expected}) | "
                             f"{_cell(_decimal(_machine(row, 'draga', 'approx_hours', None)))} | {work_cell}"
                             f"{_cell(_machine(row, 'vagoneta', 'max_simultaneous', None))} | "
                             f"{_decimal(row['longest_gap_hours'], 1)} h | {_cell(', '.join(flags))} |")
            lines.append("")
            alerts = [(row["date"], a) for row in report["days"] for a in row["alerts"]]
            if alerts:
                lines += ["## Alertas", ""] + [f"- **{d}** · {ALERT_TEXT[a['type']]}: {a['detail']}" for d, a in alerts] + [""]
        lines += ["Las horas con draga son aproximadas: cada foto con draga cuenta la mitad del hueco hasta sus vecinas."
                  " «A la vez» es el máximo de cajas en una sola foto, no unidades distintas."
                  " Trabajando o parada sale de comparar la zona de la draga con las fotos vecinas de la misma cámara:"
                  " es aproximado. Los vehículos detectados y la calzada fuera de la zona de obra no cuentan;"
                  " un carro que ningún detector marca todavía puede hacer que una draga quieta cuente como trabajando.", ""]
    return "\n".join(lines)


def register(app, config):
    """Rutas de solo lectura; se montan también bajo /maquinaria con su propia configuración."""
    from fastapi.responses import JSONResponse, Response

    no_store = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

    def build(date_from, date_to, camera_down_hours, include_filtered=False):
        return daily_report(config(), date_from, date_to, camera_down_hours, include_filtered=include_filtered)

    @app.get("/api/daily-report")
    def daily(date_from: str | None = None, date_to: str | None = None, camera_down_hours: float | None = None,
              include_filtered: bool = False):
        return JSONResponse(build(date_from, date_to, camera_down_hours, include_filtered), headers=no_store)

    @app.get("/api/daily-report.csv")
    def daily_csv(date_from: str | None = None, date_to: str | None = None, camera_down_hours: float | None = None,
                  include_filtered: bool = False):
        return Response(report_csv([build(date_from, date_to, camera_down_hours, include_filtered)]),
                        media_type="text/csv; charset=utf-8",
                        headers={**no_store, "Content-Disposition": 'attachment; filename="resumen-diario.csv"'})

    @app.get("/api/daily-report.md")
    def daily_md(date_from: str | None = None, date_to: str | None = None, camera_down_hours: float | None = None,
                 include_filtered: bool = False):
        return Response(report_markdown([build(date_from, date_to, camera_down_hours, include_filtered)]),
                        media_type="text/markdown; charset=utf-8",
                        headers={**no_store, "Content-Disposition": 'attachment; filename="resumen-diario.md"'})


def run_cli(config_paths, date_from=None, date_to=None, camera_down_hours=None, output=None, include_filtered=False):
    """Comando `obra daily-report`: una o varias obras, escribe .md y .csv locales."""
    from pathlib import Path

    from .storage import settings

    reports = [daily_report(settings(path), date_from, date_to, camera_down_hours, include_filtered=include_filtered)
               for path in config_paths]
    markdown, table = report_markdown(reports), report_csv(reports)
    written = []
    if output:
        folder = Path(output)
        folder.mkdir(parents=True, exist_ok=True)
        suffix = (date_from or "") + ("_" + date_to if date_to and date_to != date_from else "")
        stem = "resumen-diario" + (f"-{suffix}" if suffix else "")
        for name, body in ((f"{stem}.md", markdown), (f"{stem}.csv", table)):
            (folder / name).write_text(body, encoding="utf-8")
            written.append(str(folder / name))
    return {"obras": [r["obra"] for r in reports], "summary": {r["obra"]: r["summary"] for r in reports},
            "alerts": [{"obra": r["obra"], "date": d["date"], **a} for r in reports for d in r["days"] for a in d["alerts"]
                       if a["type"] != "sin_procesar"],
            "files": written, "markdown": None if output else markdown}
