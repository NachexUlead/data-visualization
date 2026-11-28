"""Inventario de cámaras por periodo: vistas no usables, rotación por origen y fecha, y horario diurno.

Configuración (todas las claves son opcionales):

    "camera_periods": [
      {"name": "L0", "from": "2025-09-11T07:55:26", "to": "2025-09-17T19:19:26",
       "usable": false, "reason": "Pruebas en interiores"},
      {"name": "L3-tratadas", "path_prefix": "imagenes_tratadas/", "from": "2026-02-11T12:24:18",
       "rotation": 0},
      {"name": "L3-crudas", "from": "2026-04-17T14:30:02", "rotation": 180}
    ],
    "daylight": ["05:30", "18:00"]

Las fechas son hora local de la cámara (la del nombre de archivo), sin zona. ``from`` es inclusivo y
``to`` también; sin ``from`` o ``to`` el periodo queda abierto. ``folder`` limita el periodo a una
``folder_hint`` exacta y ``path_prefix`` al inicio de la ruta. Gana el primer periodo que coincide
y declara la clave pedida (``rotation`` o ``usable``), así que los periodos más específicos van antes.

``reference`` (opcional) es la ruta de una foto del inventario que muestra el encuadre correcto del
tramo. Sin ella, ``obra quality`` elige como referencia la foto más parecida al resto del tramo.
"""

import re
from datetime import datetime, time

DATE_FOLDER = re.compile(r"^\d{4}-?\d{2}-?\d{2}$")

PERIOD_KEYS = {"name", "folder", "path_prefix", "from", "to", "rotation", "usable", "reason", "reference"}


def _moment(value):
    """Hora local de pared de una captura o de un límite de periodo."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed.replace(tzinfo=None)


def _clock(value):
    try:
        return time.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("daylight debe ser [\"HH:MM\", \"HH:MM\"].") from None


def periods(c):
    items = c.get("camera_periods") or []
    if not isinstance(items, list):
        raise ValueError("camera_periods debe ser una lista.")
    for item in items:
        if not isinstance(item, dict) or set(item) - PERIOD_KEYS:
            raise ValueError(f"Periodo de cámara no válido: {item}")
        for key in ("from", "to"):
            if key in item and _moment(item[key]) is None:
                raise ValueError(f"Fecha no válida en camera_periods: {item[key]}")
        if "rotation" in item and (isinstance(item["rotation"], bool) or item["rotation"] not in (0, 180)):
            raise ValueError("La rotación de un periodo debe ser 0 o 180.")
        if "usable" in item and not isinstance(item["usable"], bool):
            raise ValueError("usable debe ser true o false.")
        if "reference" in item and (not isinstance(item["reference"], str) or not item["reference"].strip()):
            raise ValueError("reference debe ser la ruta de una foto del inventario.")
    return items


def _matches(period, entry, moment):
    if "folder" in period and entry.get("folder_hint") != period["folder"]:
        return False
    if "path_prefix" in period and not entry.get("path", "").startswith(period["path_prefix"]):
        return False
    if moment is None:
        return "from" not in period and "to" not in period
    if "from" in period and moment < _moment(period["from"]):
        return False
    if "to" in period and moment > _moment(period["to"]):
        return False
    return True


def period_value(c, entry, key):
    """(valor, periodo) del primer periodo que coincide y declara ``key``; (None, None) si ninguno."""
    moment = _moment(entry.get("captured_at"))
    for period in periods(c):
        if key in period and _matches(period, entry, moment):
            return period[key], period
    return None, None


def tramo_for(c, entry):
    """(clave, periodo) del tramo de cámara de una foto, para compararla con su vista de referencia.

    El tramo es el primer periodo usable que coincide (los no usables se descartan antes por regla).
    Sin periodo, el tramo es la cámara entera (la carpeta sin las subcarpetas diarias).
    """
    moment = _moment(entry.get("captured_at"))
    for index, period in enumerate(periods(c)):
        if period.get("usable") is False or not _matches(period, entry, moment):
            continue
        name = period.get("name") or f"periodo {index + 1}"
        key = f"{camera_key(entry)}|{name}" if "folder" in period else name
        return key, period
    return camera_key(entry), None


def camera_key(entry):
    """Cámara de una foto: su carpeta sin las subcarpetas diarias (``20251006``, ``2026-02-12``)."""
    parts = [p for p in (entry.get("folder_hint") or "").split("/") if p and p != "." and not DATE_FOLDER.match(p)]
    return "/".join(parts) or "."


def period_flags(c, entry):
    """Marcas que no requieren abrir la foto: periodo no usable y fotos nocturnas."""
    flags, reasons = [], []
    usable, period = period_value(c, entry, "usable")
    if usable is False:
        flags.append("periodo_no_usable")
        reasons.append(period.get("reason") or period.get("name") or "Periodo no usable")
    window = c.get("daylight")
    moment = _moment(entry.get("captured_at"))
    if window and moment:
        if not isinstance(window, list) or len(window) != 2:
            raise ValueError("daylight debe ser [\"HH:MM\", \"HH:MM\"].")
        start, end = _clock(window[0]), _clock(window[1])
        if not start <= moment.time() < end:
            flags.append("noche")
    return flags, reasons
