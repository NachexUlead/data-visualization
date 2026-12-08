"""Grouping and time windows shared by tracking and traffic filtering."""
from collections import defaultdict
from datetime import datetime
from statistics import median

DEFAULT_GAP_MINUTES = 30


def _moment(entry):
    try:
        return datetime.fromisoformat(entry["captured_at"]) if entry.get("captured_at") else None
    except ValueError:
        return None


def camera_sequences(entries):
    """Fotos con hora agrupadas por cámara (carpeta) y día, en orden."""
    groups = defaultdict(list)
    for entry in entries:
        moment = _moment(entry)
        if moment:
            groups[(entry.get("folder_hint") or ".", moment.date())].append((moment, entry))
    return {key: sorted(value, key=lambda item: (item[0], item[1]["id"])) for key, value in groups.items()}


def auto_gap_minutes(sequences):
    """2,5 veces el intervalo típico (mediana) de la cámara, entre 10 y 180 minutos."""
    per_camera = defaultdict(list)
    for (camera, _), photos in sequences.items():
        for (a, _), (b, _) in zip(photos, photos[1:]):
            seconds = (b - a).total_seconds()
            if seconds > 0:
                per_camera[camera].append(seconds / 60)
    # Con menos de 3 intervalos no hay un ritmo confiable; se usa el valor por omisión (30 min).
    return {camera: min(180.0, max(10.0, 2.5 * median(gaps))) for camera, gaps in per_camera.items() if len(gaps) >= 3}


def window_for(sequence, index, steps, max_gap_seconds):
    """Hasta `steps` fotos antes y después, sin saltar huecos mayores que el máximo."""
    before, after = [], []
    i = index
    while i > 0 and len(before) < steps and (sequence[i][0] - sequence[i - 1][0]).total_seconds() <= max_gap_seconds:
        i -= 1
        before.insert(0, sequence[i][1])
    i = index
    while i + 1 < len(sequence) and len(after) < steps and (sequence[i + 1][0] - sequence[i][0]).total_seconds() <= max_gap_seconds:
        i += 1
        after.append(sequence[i][1])
    return before, after
