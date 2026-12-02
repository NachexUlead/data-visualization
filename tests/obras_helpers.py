"""Para las pruebas: deja una obra registrada en disco, igual que las que ya existen.

La página ya no crea obras; las pruebas escriben ``obra.json`` y ``config.json`` directamente.
"""
from obra.obras import DEFAULT_FILTERS
from obra.storage import now, write_json


def register(obras, slug, name, folder, read=True):
    path = obras.base / slug
    path.mkdir(parents=True)
    write_json(path / "config.json", {
        "obra_name": name, "images_root": str(folder), "output_dir": "resultados",
        "capture_timezone": "America/Costa_Rica", "filename_format": None, "gap_minutes": 120,
        "control_path_column": None, "exif_dates": True, "camera_rotation": {"*": 0},
        "daylight": ["05:30", "18:00"], "detection_filters": DEFAULT_FILTERS, "daily_report": {"obra_name": name}})
    write_json(path / "obra.json", {"slug": slug, "nombre": name, "creada": now(),
                                    "origen": {"tipo": "carpeta", "ruta": str(folder)}, "cada_minutos": 15, "zonas": {}})
    if read:
        obras.start(slug, "preparar")
        assert obras.wait()
    return slug
