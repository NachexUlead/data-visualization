"""Informe semanal por obra: una página HTML imprimible para compartir con el equipo.

Junta lo que ya calculan otras partes, sin correr el detector ni enviar nada fuera:

- línea de tiempo de maquinaria por hora (``activity_for``),
- resumen diario y alertas de cámara (``daily_report``),
- horas con la draga trabajando, parada o sin dato (si se corrió ``obra work-state``),
- mapa de calor de la semana (``heatmap_for`` y ``render_png``),
- una sección corta de límites.

La semana va de lunes a domingo (semana ISO). Sin semana pedida se usa la de la foto
más reciente. El HTML es autocontenido (estilos y mapa de calor incrustados), así que
se puede guardar, abrir sin conexión o imprimir como PDF desde el navegador.
"""
import base64
import json
from datetime import date as Date, datetime, timedelta
from html import escape
from io import BytesIO

STATE_LABELS = {"trabajando": "trabajando", "parada": "parada", "sin_dato": "sin dato"}
DAY_NAMES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
          "octubre", "noviembre", "diciembre"]
ALERT_TEXT = {"camara_caida": "Cámara caída", "sin_fotos": "Sin fotos de día", "pocas_fotos": "Pocas fotos",
              "sin_procesar": "Fotos sin procesar", "camara_movida": "Cámara movida"}


def parse_week(value):
    """Lunes de la semana pedida: ``AAAA-Www`` (semana ISO) o cualquier fecha ``AAAA-MM-DD`` de esa semana."""
    if value in (None, ""):
        return None
    text = str(value).strip()
    try:
        if "W" in text.upper():
            year, week = text.upper().split("-W")
            return Date.fromisocalendar(int(year), int(week), 1)
        day = Date.fromisoformat(text)
        return day - timedelta(days=day.weekday())
    except (TypeError, ValueError) as exc:
        raise ValueError("week debe ser una semana AAAA-Www (por ejemplo 2026-W03) o una fecha AAAA-MM-DD.") from exc


def week_id(monday):
    year, week, _ = monday.isocalendar()
    return f"{year}-W{week:02d}"


def _long_date(day, year=True):
    return f"{day.day} de {MONTHS[day.month - 1]}" + (f" de {day.year}" if year else "")


def _period_text(monday):
    sunday = monday + timedelta(days=6)
    first = _long_date(monday, year=monday.year != sunday.year)
    return f"lunes {first} al domingo {_long_date(sunday)}"


def available_weeks(inventory):
    days = sorted({e["captured_date"] for e in inventory.get("entries", []) if e.get("captured_date")})
    weeks = []
    for day in days:
        monday = Date.fromisoformat(day)
        monday -= timedelta(days=monday.weekday())
        if not weeks or weeks[-1] != monday:
            weeks.append(monday)
    return weeks


def _heatmap(c, first, last, include_filtered):
    """Mapa de calor de la semana como JPEG incrustable; None si no hay detección o no se pudo dibujar."""
    from .heatmap import heatmap_for, public, render_png

    try:
        value = heatmap_for(c, first, last, include_filtered=include_filtered)
    except ValueError as exc:
        return {"available": False, "note": str(exc)}
    s = value["summary"]
    info = {"available": False, "view": value["view"], "view_label": value["view_label"],
            "views": value["views"], "summary": s, "note": None}
    if not value["detection_available"]:
        info["note"] = "Sin detección activa."
        return info
    if not s["processed_photos"]:
        info["note"] = "No hay fotos procesadas en esta semana."
        return info
    try:
        png = render_png(c, value, width=1100)
    except Exception as exc:  # foto de referencia inaccesible (Drive sin red, archivo movido): el informe sigue.
        info["note"] = f"No se pudo dibujar el mapa de calor ({type(exc).__name__})."
        return info
    from PIL import Image
    with Image.open(BytesIO(png)) as image, BytesIO() as out:
        # Sin la banda de leyenda de render_png: el informe pone su propia leyenda en HTML.
        w, h = image.size
        band = round(150 * max(1.0, w / 1280))
        image.convert("RGB").crop((0, 0, w, max(1, h - band))).save(out, format="JPEG", quality=86, optimize=True)
        info["jpeg_base64"] = base64.b64encode(out.getvalue()).decode("ascii")
    info["available"] = True
    info["reference"] = public(value).get("reference")
    return info


def weekly_report(c, week=None, include_filtered=False, now=None, with_heatmap=True):
    from .activity import activity_for
    from .analysis import inventory as read_inventory
    from .daily_report import daily_report, obra_name

    inv = read_inventory(c)
    weeks = available_weeks(inv)
    monday = parse_week(week) or (weeks[-1] if weeks else None)
    if monday is None:
        raise ValueError("La obra no tiene fotos con fecha: no hay semana que informar.")
    sunday = monday + timedelta(days=6)
    first, last = monday.isoformat(), sunday.isoformat()
    daily = daily_report(c, first, last, now=now, include_filtered=include_filtered)
    activity = activity_for(c, include_filtered=include_filtered)
    by_date = {row["date"]: row for row in activity["days"]}
    previous = monday - timedelta(days=7)
    before = daily_report(c, previous.isoformat(), (monday - timedelta(days=1)).isoformat(), now=now,
                          include_filtered=include_filtered) if previous in weeks else None

    days = []
    for i in range(7):
        day = monday + timedelta(days=i)
        key = day.isoformat()
        act = by_date.get(key)
        days.append({"date": key, "weekday": DAY_NAMES[i],
                     "hours": act["hours"] if act else [None] * 24,
                     "hour_states": act["hour_states"] if act else [None] * 24,
                     "daily": next((r for r in daily["days"] if r["date"] == key), None)})

    s = daily["summary"]
    classes = activity["classes"]
    days_with = {name: sum(1 for d in daily["days"] if d["machines"].get(name, {}).get("photos")) for name in classes}
    summary = {
        "photos_received": s["photos_received"], "photos_expected": s["photos_expected"],
        "coverage": round(sum(d["daylight_photos"] for d in daily["days"]) / s["photos_expected"], 3)
        if s["photos_expected"] else None,
        "photos_processed": sum(d["photos_processed"] for d in daily["days"]),
        "draga_hours": s["draga_hours"], "draga_work_hours": s["draga_work_hours"],
        "draga_days": days_with.get("draga", 0), "vagoneta_days": days_with.get("vagoneta", 0),
        "max_dragas": max((d["machines"].get("draga", {}).get("max_simultaneous", 0) for d in daily["days"]), default=0),
        "max_vagonetas": s["max_vagonetas"],
        "camera_down_alerts": s["camera_down_alerts"], "days_with_alerts": s["days_with_alerts"],
        "camera_moved_alerts": s.get("camera_moved_alerts", 0),
        "days": s["days"],
    }
    comparison = None
    if before:
        comparison = {"week": week_id(previous), "draga_hours": before["summary"]["draga_hours"],
                      "draga_work_hours": before["summary"]["draga_work_hours"],
                      "photos_received": before["summary"]["photos_received"],
                      "max_vagonetas": before["summary"]["max_vagonetas"]}
    index = weeks.index(monday) if monday in weeks else None
    return {
        "obra": obra_name(c, inv),
        "week": week_id(monday),
        "date_from": first, "date_to": last,
        "period": _period_text(monday),
        "generated_at": daily["generated_at"],
        "classes": classes,
        "detection_available": activity["detection_available"],
        "parameters": {**daily["parameters"], "date_from": first, "date_to": last},
        "summary": summary,
        "previous_week": comparison,
        "days": days,
        "alerts": [{"date": d["date"], **a} for d in daily["days"] for a in d["alerts"]],
        "heatmap": _heatmap(c, first, last, include_filtered) if with_heatmap else None,
        "navigation": {
            "weeks": [week_id(w) for w in weeks],
            "previous": week_id(weeks[index - 1]) if index else None,
            "next": week_id(weeks[index + 1]) if index is not None and index + 1 < len(weeks) else None,
        },
    }


def public(value):
    """JSON sin la imagen incrustada (se pide aparte como HTML o PNG)."""
    data = {**value}
    if data.get("heatmap"):
        data["heatmap"] = {k: v for k, v in data["heatmap"].items() if k != "jpeg_base64"}
    return data


# --- HTML -----------------------------------------------------------------------------------------

def _num(value, digits=1):
    return "—" if value is None else f"{value:.{digits}f}".replace(".", ",")


def _hours(value):
    if value is None:
        return "—"
    if value < 1:
        return f"{round(value * 60)} min"
    return f"{_num(value)} h"


def _short(day):
    y, m, d = day.split("-")
    return f"{d}/{m}"


def _delta(now_value, before_value, unit=" h"):
    if before_value is None or now_value is None:
        return ""
    diff = now_value - before_value
    if abs(diff) < 0.05:
        return '<span class="delta">igual que la semana anterior</span>'
    sign = "+" if diff > 0 else "−"
    return f'<span class="delta">{sign}{_num(abs(diff))}{unit} frente a la semana anterior</span>'


def hour_range(value):
    """Horas a dibujar: el horario de luz más cualquier hora con fotos esa semana (las noches vacías no ocupan sitio)."""
    start, end = value["parameters"].get("daylight") or [6, 18]
    used = [h for d in value["days"] for h, slot in enumerate(d["hours"]) if slot is not None]
    return min([start] + used), max([end] + [h + 1 for h in used])


CELL_W, LABEL_W, DRAGA_H, VAG_H, ROW_GAP, TOP = 46, 118, 20, 10, 10, 22


def _timeline_svg(value):
    """7 filas (lunes a domingo) por 24 horas. Arriba la draga por estado, abajo las vagonetas."""
    classes = value["classes"]
    has_draga, has_vag = "draga" in classes, "vagoneta" in classes
    row_h = (DRAGA_H if has_draga else 0) + (VAG_H + 2 if has_vag else 0) or DRAGA_H
    daylight = value["parameters"].get("daylight") or [6, 18]
    first_h, last_h = hour_range(value)
    span = last_h - first_h
    width = LABEL_W + span * CELL_W
    height = TOP + 7 * (row_h + ROW_GAP)
    parts = [f'<svg class="timeline" viewBox="0 0 {width} {height}" role="img" '
             f'aria-label="Línea de tiempo de la semana por hora">',
             '<defs><pattern id="rayas" width="4" height="4" patternUnits="userSpaceOnUse" '
             'patternTransform="rotate(45)"><rect width="4" height="4" fill="#fbe7c8"/>'
             '<rect width="2" height="4" fill="#d97706"/></pattern></defs>']
    # Horario de luz: banda suave detrás de las celdas.
    x0 = LABEL_W + (max(daylight[0], first_h) - first_h) * CELL_W
    x1 = LABEL_W + (min(daylight[1], last_h) - first_h) * CELL_W
    parts.append(f'<rect x="{x0}" y="{TOP - 4}" width="{x1 - x0}" height="{height - TOP + 2}" fill="#fff8e6"/>')
    for hour in range(first_h, last_h + 1):
        if hour % 3 and hour not in (first_h, last_h):
            continue
        x = LABEL_W + (hour - first_h) * CELL_W
        parts.append(f'<line x1="{x}" y1="{TOP - 6}" x2="{x}" y2="{height - 4}" stroke="#d2e7f5" stroke-width="1"/>')
        if hour < last_h:
            parts.append(f'<text x="{x + 2}" y="{TOP - 9}" class="tick">{hour:02d} h</text>')
    for i, day in enumerate(value["days"]):
        y = TOP + i * (row_h + ROW_GAP)
        label = f"{day['weekday'][:3]} {_short(day['date'])}"
        parts.append(f'<text x="0" y="{y + row_h / 2 + 4}" class="day">{escape(label)}</text>')
        for hour in range(first_h, last_h):
            slot, states = day["hours"][hour], (day["hour_states"][hour] or {})
            x = LABEL_W + (hour - first_h) * CELL_W + 1
            w = CELL_W - 2
            yy = y
            title = f"{label}, {hour:02d}:00 · "
            if slot is None:
                parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{row_h}" rx="2" class="empty">'
                             f'<title>{escape(title)}sin fotos</title></rect>')
                continue
            bits = []
            if has_draga:
                n, state = slot.get("draga", 0), states.get("draga")
                if n:
                    fill = {"parada": "url(#rayas)", "sin_dato": "#ffffff"}.get(state, "#d97706")
                    stroke = ' stroke="#d97706" stroke-width="1.5"' if state == "sin_dato" else ""
                    word = f" ({STATE_LABELS[state]})" if state else ""
                    bits.append(f"{n} draga{'s' if n > 1 else ''}{word}")
                else:
                    fill, stroke = "#dcebf6", ""
                parts.append(f'<rect x="{x}" y="{yy}" width="{w}" height="{DRAGA_H}" rx="2" fill="{fill}"{stroke}/>')
                yy += DRAGA_H + 2
            if has_vag:
                n = slot.get("vagoneta", 0)
                opacity = min(1, .35 + .22 * n) if n else 1
                fill = "#2f7fc1" if n else "#dcebf6"
                parts.append(f'<rect x="{x}" y="{yy}" width="{w}" height="{VAG_H}" rx="2" fill="{fill}" '
                             f'fill-opacity="{opacity:.2f}"/>')
                if n:
                    bits.append(f"{n} vagoneta{'s' if n > 1 else ''}")
            parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{row_h}" fill="transparent">'
                         f'<title>{escape(title + (", ".join(bits) or "fotos sin maquinaria"))}</title></rect>')
    parts.append("</svg>")
    return "".join(parts)


def _legend(value):
    items = []
    if "draga" in value["classes"]:
        work = value["summary"]["draga_work_hours"]
        if work:
            items += ['<span><i style="background:#d97706"></i>Draga trabajando</span>',
                      '<span><i class="rayas"></i>Draga parada</span>',
                      '<span><i style="background:#fff;border:1.5px solid #d97706"></i>Draga sin dato</span>']
        else:
            items.append('<span><i style="background:#d97706"></i>Draga en la foto</span>')
    if "vagoneta" in value["classes"]:
        items.append('<span><i style="background:#2f7fc1"></i>Vagonetas (más oscuro = más a la vez)</span>')
    items += ['<span><i style="background:#dcebf6"></i>Fotos sin maquinaria</span>',
              '<span><i class="empty"></i>Sin fotos</span>',
              '<span><i style="background:#fff8e6;border:1px solid #f0dca8"></i>Horario de luz</span>']
    return '<div class="legend">' + "".join(items) + "</div>"


def _tile(label, main, detail=""):
    return (f'<div class="tile"><span class="label">{label}</span><span class="main">{main}</span>'
            f'{f"<span class=detail>{detail}</span>" if detail else ""}</div>')


def _tiles(value):
    s, before = value["summary"], value["previous_week"] or {}
    tiles = []
    if "draga" in value["classes"]:
        tiles.append(_tile("Draga en las fotos", _hours(s["draga_hours"]),
                           f"{s['draga_days']} de 7 días · hasta {s['max_dragas']} a la vez"
                           + (f"<br>{_delta(s['draga_hours'], before.get('draga_hours'))}" if before else "")))
        work = s["draga_work_hours"]
        if work:
            total = sum(work.values()) or 1
            tiles.append(_tile("Draga trabajando", _hours(work["trabajando"]),
                               f"{round(100 * work['trabajando'] / total)} % del tiempo con draga<br>"
                               f"parada {_hours(work['parada'])} · sin dato {_hours(work['sin_dato'])}"))
    if "vagoneta" in value["classes"]:
        tiles.append(_tile("Vagonetas a la vez (máx.)", str(s["max_vagonetas"]),
                           f"{s['vagoneta_days']} de 7 días con vagonetas"
                           + (f"<br>semana anterior: {before['max_vagonetas']}" if before else "")))
    coverage = f"{round(100 * s['coverage'])} % de las esperadas de día" if s["coverage"] is not None else "sin estimar lo esperado"
    tiles.append(_tile("Fotos recibidas", str(s["photos_received"]),
                       f"{coverage}<br>{s['photos_processed']} con detección"))
    tiles.append(_tile("Alertas de cámara", str(s["camera_down_alerts"]),
                       f"{s['days_with_alerts']} de {s['days']} días con alguna alerta"
                       + (f"<br>{s['camera_moved_alerts']} de cámara movida" if s.get("camera_moved_alerts") else "")))
    return '<div class="tiles">' + "".join(tiles) + "</div>"


def _day_table(value):
    with_work = bool(value["summary"]["draga_work_hours"])
    head = ["Día", "Fotos (de día / esperadas)"]
    if "draga" in value["classes"]:
        head += ["Draga en fotos", "Primera – última"] + (["Trabajando / parada / sin dato"] if with_work else [])
    if "vagoneta" in value["classes"]:
        head.append("Vagonetas a la vez")
    head += ["Mayor hueco", "Alertas"]
    rows = ["<tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr>"]
    for day in value["days"]:
        d = day["daily"]
        name = f"{day['weekday'].capitalize()} {_short(day['date'])}"
        if d is None:
            rows.append(f'<tr class="future"><td>{name}</td><td colspan="{len(head) - 1}">Todavía no llega</td></tr>')
            continue
        expected = "?" if d["photos_expected"] is None else d["photos_expected"]
        cells = [name + (" <small>(en curso)</small>" if d["partial_day"] else ""),
                 f"{d['photos_received']} ({d['daylight_photos']} / {expected})"]
        if "draga" in value["classes"]:
            m = d["machines"].get("draga", {})
            cells.append(_hours(m.get("approx_hours")) if m.get("photos") else "—")
            cells.append(f"{m['first_seen']} – {m['last_seen']}" if m.get("first_seen") else "—")
            if with_work:
                w = m.get("work_hours")
                cells.append(f"{_num(w['trabajando'])} / {_num(w['parada'])} / {_num(w['sin_dato'])} h" if w and m.get("photos") else "—")
        if "vagoneta" in value["classes"]:
            v = d["machines"].get("vagoneta", {}).get("max_simultaneous", 0)
            cells.append(str(v) if v else "—")
        cells.append(f"{_num(d['longest_gap_hours'])} h")
        flags = sorted({ALERT_TEXT.get(a["type"], a["type"]) for a in d["alerts"]})
        cells.append(", ".join(flags) or "—")
        cls = ' class="alert"' if any(a["type"] in {"camara_caida", "sin_fotos", "camara_movida"} for a in d["alerts"]) else ""
        rows.append(f"<tr{cls}>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    return '<table class="days">' + "".join(rows) + "</table>"


def _alerts(value):
    if not value["alerts"]:
        return "<p>Sin alertas esta semana: todas las cámaras mandaron fotos de día con normalidad.</p>"
    items = [f"<li><strong>{_short(a['date'])}</strong> · {ALERT_TEXT.get(a['type'], a['type'])}: "
             f"{escape(a['detail'])}</li>" for a in value["alerts"]]
    return '<ul class="alerts">' + "".join(items) + "</ul>"


def _heatmap_html(value):
    h = value.get("heatmap")
    if not h:
        return ""
    if not h.get("available"):
        return f'<p class="muted">{escape(h.get("note") or "Mapa de calor no disponible.")}</p>'
    others = [v for v in h["views"] if v["id"] != h["view"]]
    note = ""
    if others:
        names = ", ".join(f"{escape(v['label'])} ({v['photos']} fotos)" for v in others)
        note = f'<p class="muted">Se muestra la vista con más fotos. Otras vistas esta semana: {names}.</p>'
    return (f'<figure class="heatmap"><img alt="Mapa de calor de la semana sobre una foto de la obra" '
            f'src="data:image/jpeg;base64,{h["jpeg_base64"]}"><figcaption>{escape(h["view_label"] or "")}: '
            f'{h["summary"]["photos_with_machines"]} de {h["summary"]["processed_photos"]} fotos procesadas con '
            f'maquinaria.</figcaption></figure>'
            f'<div class="ramp"><span>0 %</span><i></i><span>{_num(h["summary"]["peak_percent"])} % de las fotos'
            f' (máximo)</span></div><p class="muted">Más oscuro = más fotos con una máquina en ese punto.</p>{note}')


def _limits(value):
    p = value["parameters"]
    weights = escape(p.get("weights_name") or "sin detección")
    items = [
        f"<strong>La detección es aproximada.</strong> El modelo ({weights}, confianza mínima "
        f"{_num(p.get('min_score'), 2)}) puede perder una máquina lejana, tapada o de noche, o marcar algo que no es.",
        "<strong>No dice qué máquina es.</strong> «A la vez» es el máximo de cajas en una sola foto. "
        "El informe no identifica unidades: dos días con draga pueden ser la misma o dos distintas.",
        "<strong>Las horas no son horas máquina.</strong> Cada foto con draga cuenta la mitad del hueco hasta las "
        f"fotos vecinas, con tope de {p.get('gap_minutes')} min. Si la cámara no manda fotos, esas horas no se cuentan.",
    ]
    if value["summary"]["draga_work_hours"]:
        items.append("<strong>Trabajando o parada es una estimación</strong> que compara la zona de la draga con "
                     "fotos seguidas de la misma cámara. Un vehículo que ningún detector marca puede hacer que una "
                     "draga quieta cuente como trabajando.")
    else:
        items.append("Trabajando o parada no está calculado para esta corrida (comando <code>obra work-state</code>).")
    items.append("<strong>El mapa de calor marca rectángulos</strong> alrededor de cada máquina, no su huella exacta "
                 "sobre el suelo.")
    f = p.get("filters") or {}
    if f.get("configured") and not p.get("include_filtered"):
        items.append("Las cajas que el filtro de zonas descarta (fuera de la obra, objetos fijos, fotos aisladas) "
                     "no se cuentan.")
    return '<ul class="limits">' + "".join(f"<li>{i}</li>" for i in items) + "</ul>"


CSS = """
:root { --ink:#1f2d3a; --muted:#526b7e; --line:#d2e7f5; --soft:#f0f8ff; --draga:#d97706; --vag:#2f7fc1; }
* { box-sizing: border-box; }
body { margin: 0; background: #f4faff; color: var(--ink); font: 15px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width: 1040px; margin: 0 auto; padding: 28px 20px 48px; background: #fff; }
header.top { display: flex; justify-content: space-between; gap: 16px; align-items: flex-start; border-bottom: 2px solid var(--ink); padding-bottom: 12px; }
.eyebrow { font-size: 12px; letter-spacing: .08em; color: var(--muted); text-transform: uppercase; }
h1 { font-size: 28px; margin: 2px 0 4px; }
h2 { font-size: 18px; margin: 28px 0 10px; padding-bottom: 4px; border-bottom: 1px solid var(--line); }
.period { margin: 0; color: var(--muted); }
.actions { display: flex; gap: 8px; flex-wrap: wrap; justify-content: flex-end; }
.actions a, .actions button { font: inherit; font-size: 14px; color: #285c7a; background: #fff; border: 1px solid #accde4; border-radius: 8px; padding: 7px 12px; text-decoration: none; cursor: pointer; }
.actions a[aria-disabled="true"] { opacity: .4; pointer-events: none; }
.example { background: #fff4d6; border: 1px solid #f0c75e; border-radius: 8px; padding: 8px 12px; margin: 14px 0 0; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; margin-top: 18px; }
.tile { border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; background: var(--soft); display: flex; flex-direction: column; gap: 2px; }
.tile .label { font-size: 13px; color: var(--muted); }
.tile .main { font-size: 24px; font-weight: 700; }
.tile .detail { font-size: 13px; color: var(--muted); }
.delta { font-weight: 600; color: var(--ink); }
svg.timeline { width: 100%; height: auto; display: block; }
svg .tick { font-size: 11px; fill: var(--muted); }
svg .day { font-size: 13px; fill: var(--ink); }
svg .empty { fill: #f7fafc; stroke: #d2e7f5; stroke-dasharray: 3 2; }
.legend { display: flex; flex-wrap: wrap; gap: 6px 16px; font-size: 13px; color: var(--muted); margin-top: 8px; }
.legend i { display: inline-block; width: 14px; height: 12px; border-radius: 2px; vertical-align: -1px; margin-right: 5px; }
.legend i.rayas { background: repeating-linear-gradient(135deg, var(--draga) 0 2px, #fbe7c8 2px 4px); }
.legend i.empty { background: #f7fafc; border: 1px dashed #accde4; }
table.days { width: 100%; border-collapse: collapse; font-size: 14px; }
table.days th, table.days td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
table.days th { font-size: 12px; color: var(--muted); font-weight: 600; }
table.days tr.alert td { background: #fff1f0; }
table.days tr.future td { color: var(--muted); }
ul.alerts, ul.limits { padding-left: 20px; margin: 6px 0; }
ul.alerts li, ul.limits li { margin: 4px 0; }
figure.heatmap { margin: 0; }
figure.heatmap img { width: 100%; height: auto; border: 1px solid var(--line); border-radius: 6px; }
.ramp { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--muted); margin-top: 8px; }
.ramp i { display: inline-block; width: 220px; height: 12px; border-radius: 2px; background: linear-gradient(90deg, #cce3fd, #6aabf1, #2370cd, #0e3d7e); }
figcaption, .muted { color: var(--muted); font-size: 13px; }
footer { margin-top: 28px; padding-top: 10px; border-top: 1px solid var(--line); color: var(--muted); font-size: 12px; }
.cols { display: grid; grid-template-columns: 1fr 1fr; gap: 24px; }
@media (max-width: 720px) { .cols { grid-template-columns: 1fr; } header.top { flex-direction: column; } table.days { font-size: 12px; } }
@page { size: A4 portrait; margin: 12mm; }
@media print {
  body { background: #fff; font-size: 12px; }
  main { max-width: none; padding: 0; }
  .actions { display: none; }
  h2 { break-after: avoid; margin-top: 18px; }
  .tiles, figure.heatmap, svg.timeline, table.days tr { break-inside: avoid; }
  .tile { background: #fff; }
  * { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
}
"""


def render_html(value, links=True, example_note=None):
    """Página completa. ``links`` agrega navegación entre semanas (solo cuando la sirve el visor)."""
    nav = value["navigation"]
    actions = ""
    if links:
        def week_link(week, text):
            href = f"?week={week}" if week else "#"
            disabled = "" if week else ' aria-disabled="true"'
            return f'<a href="{escape(href)}"{disabled}>{text}</a>'
        actions = ('<div class="actions">' + week_link(nav["previous"], "← Semana anterior")
                   + week_link(nav["next"], "Semana siguiente →")
                   + '<button type="button" onclick="window.print()">Imprimir o guardar PDF</button></div>')
    p = value["parameters"]
    banner = f'<p class="example">{escape(example_note)}</p>' if example_note else ""
    if not value["detection_available"]:
        banner += ('<p class="example">Esta obra todavía no tiene detección activa: solo se informan fotos y alertas '
                   'de cámara.</p>')
    body = [
        f'<header class="top"><div><span class="eyebrow">Informe semanal · semana {value["week"][-2:]} de '
        f'{value["week"][:4]}</span><h1>{escape(value["obra"])}</h1>'
        f'<p class="period">Del {value["period"]}</p></div>{actions}</header>',
        banner,
        _tiles(value),
    ]
    if value["classes"]:
        body += ["<h2>Línea de tiempo de la semana</h2>",
                 "<p class=\"muted\">Cada cuadro es una hora. Pasa el cursor para ver el detalle.</p>",
                 _timeline_svg(value), _legend(value)]
    body += ["<h2>Día por día</h2>", _day_table(value),
             '<div class="cols"><section><h2>Alertas de cámara</h2>', _alerts(value),
             "</section><section><h2>Límites de este informe</h2>", _limits(value), "</section></div>"]
    if value.get("heatmap"):
        body += ["<h2>Dónde estuvo la maquinaria</h2>", _heatmap_html(value)]
    expected = (f"{p['expected_per_camera']} fotos de día por cámara ({p['expected_source']})"
                if p.get("expected_per_camera") is not None else "fotos esperadas sin estimar")
    body.append(f"<footer>Generado {escape(value['generated_at'])} ({escape(p['timezone'])}) en este equipo con "
                f"Obra en el Tiempo; no se envió a ningún servicio externo. Horario de luz "
                f"{p['daylight'][0]:02d}:00–{p['daylight'][1]:02d}:00 · {len(p['cameras'])} cámara(s) · {expected} · "
                f"cámara caída tras {_num(p['camera_down_hours'])} h sin fotos.</footer>")
    title = f"Informe semanal {value['week']} · {value['obra']}"
    return (f'<!doctype html><html lang="es"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{escape(title)}</title><style>{CSS}</style></head><body><main>"
            + "".join(body) + "</main></body></html>")


# --- API y comando --------------------------------------------------------------------------------

def register(app, config):
    """Rutas de solo lectura; se montan también bajo /maquinaria con su propia configuración."""
    from fastapi.responses import HTMLResponse, JSONResponse

    no_store = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

    @app.get("/api/weekly-report")
    def weekly(week: str | None = None, include_filtered: bool = False):
        value = weekly_report(config(), week, include_filtered, with_heatmap=False)
        return JSONResponse(public(value), headers=no_store)

    @app.get("/api/weekly-report.html")
    def weekly_html(week: str | None = None, include_filtered: bool = False, download: bool = False):
        value = weekly_report(config(), week, include_filtered)
        headers = {**no_store, "Content-Security-Policy": "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
                                                          "script-src 'unsafe-inline'"}
        if download:
            headers["Content-Disposition"] = f'attachment; filename="{file_stem(value)}.html"'
        return HTMLResponse(render_html(value), headers=headers)


def file_stem(value):
    obra = "".join(ch if ch.isalnum() else "-" for ch in value["obra"].lower()).strip("-") or "obra"
    return f"informe-semanal-{obra}-{value['week']}"


def run_cli(config_paths, week=None, output=None, include_filtered=False, all_weeks=False):
    """Comando `obra weekly-report`: un HTML (y su JSON) por obra y semana."""
    from pathlib import Path

    from .storage import settings

    folder = Path(output) if output else None
    written, reports = [], []
    for path in config_paths:
        c = settings(path)
        if all_weeks:
            from .analysis import inventory as read_inventory
            weeks = [week_id(w) for w in available_weeks(read_inventory(c))]
        else:
            weeks = [week]
        target = folder or c["out"] / "informes-semanales"
        target.mkdir(parents=True, exist_ok=True)
        for wanted in weeks:
            value = weekly_report(c, wanted, include_filtered)
            stem = file_stem(value)
            (target / f"{stem}.html").write_text(render_html(value, links=False), encoding="utf-8")
            (target / f"{stem}.json").write_text(json.dumps(public(value), ensure_ascii=False, indent=2), encoding="utf-8")
            written += [str(target / f"{stem}.html"), str(target / f"{stem}.json")]
            reports.append({"obra": value["obra"], "week": value["week"], "summary": value["summary"],
                            "alerts": len([a for a in value["alerts"] if a["type"] != "sin_procesar"])})
    return {"reports": reports, "files": written}
