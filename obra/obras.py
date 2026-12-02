"""«Obras»: ver y analizar las obras que ya están registradas.

Cada obra vive en su propia carpeta dentro de ``OBRA_OBRAS_DIR`` (``/data/obras`` en Docker):

- ``obra.json``: nombre, origen de las fotos y opciones elegidas en la página.
- ``config.json``: configuración normal del proyecto (la misma que usan ``obra …`` y el visor).
- ``trabajo.json``: el análisis en curso o el último, con su avance por paso.
- ``resultados/``: inventario, calidad, detecciones, capas y demás, como cualquier colección.

El visor de cada obra queda en ``/obras/<obra>/`` con las mismas pantallas que la colección
principal: línea de tiempo, resumen diario, mapa de calor, comparar fechas, informe semanal.

La página no crea obras nuevas ni baja fotos de Drive: solo muestra y analiza las que ya existen.
El análisis corre en la misma computadora, en CPU, con los pesos que haya en ``OBRA_MODELS_DIR``;
no usa internet ni servicios de pago.

El análisis es incremental: las detecciones se guardan foto por foto, así que al cancelar o si
se reinicia el servidor, «Analizar» sigue donde quedó.
"""
import importlib.util
import os
import re
import sys
import threading
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .storage import now, read_json, settings, source_key, write_json

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
# Estimación inicial para SiteSense YOLO26l a 640 px en CPU; se corrige con el tiempo real medido.
SECONDS_PER_PHOTO = 1.5
DETECTOR_PREFERENCE = ("yolo26l_construction_v1.pt",)
COCO_MODEL = "yolo11n.pt"
CLASS_LABELS = {"vagoneta": ("vagoneta", "dump_truck", "dump truck"), "draga": ("draga", "excavator")}
FREQUENCIES = (0, 5, 10, 15, 30, 60)
DEFAULT_FILTERS = {
    "views": [],
    "isolated": {"classes": ["draga"], "window_hours": 3, "min_neighbor_photos": 1},
    "static": {"classes": ["draga", "vagoneta"], "min_days": 4, "iou": 0.85},
    # Una sola caja por máquina: en proeri 7 de las 15 dragas falsas eran una segunda caja sobre la misma draga.
    "duplicates": {"containment": 0.8, "cross_class_iou": 0.7},
}
STEP_LABELS = {
    "inventario": "Leer la carpeta y ordenar por fecha y cámara",
    "calidad": "Control de calidad: noche, borrosas, cámara movida",
    "deteccion": "Detectar dragas y vagonetas",
    "vehiculos": "Separar los vehículos que solo pasan",
    "trabajo": "Calcular si cada draga trabaja o está parada",
}
PLANS = {"preparar": ("inventario",), "analizar": ("calidad", "deteccion", "vehiculos", "trabajo"),
         "zonas": ("trabajo",)}


class Cancelled(Exception):
    pass


def _has_ultralytics():
    if sys.modules.get("ultralytics") is not None:
        return True
    try:
        return importlib.util.find_spec("ultralytics") is not None
    except (ImportError, ValueError):
        return False


def thin(entries, minutes):
    """Una foto cada ``minutes`` por cámara (0 = todas). Las fotos sin hora se quedan todas."""
    if not minutes:
        return list(entries)
    chosen, last = [], {}
    for e in sorted(entries, key=lambda e: (e.get("folder_hint") or "", e.get("captured_at") or "~", e["path"])):
        at = e.get("captured_at")
        if not at:
            chosen.append(e)
            continue
        moment = datetime.fromisoformat(at).timestamp()
        camera = e.get("folder_hint") or ""
        if camera not in last or moment - last[camera] >= minutes * 60:
            chosen.append(e)
            last[camera] = moment
    return chosen


def class_mapping(names):
    """Clases del proyecto que tienen los pesos, y el nombre de cada una en los pesos."""
    lower = {str(n).lower(): str(n) for n in names}
    found = {}
    for project, aliases in CLASS_LABELS.items():
        label = next((lower[a] for a in aliases if a in lower), None)
        if label:
            found[project] = label
    return found


class Obras:
    def __init__(self, base, models_dir="/models"):
        self.base = Path(base)
        self.models_dir = Path(models_dir) if models_dir else None
        self._lock = threading.Lock()
        self._thread = None
        self._running = None
        self._cancel = threading.Event()

    @classmethod
    def from_env(cls, main_config=None):
        base = os.environ.get("OBRA_OBRAS_DIR")
        if not base:
            try:
                base = settings(main_config or os.environ.get("OBRA_CONFIG", "config.local.json"))["out"] / "obras"
            except ValueError:
                base = Path("data") / "obras"
        return cls(base, os.environ.get("OBRA_MODELS_DIR", "/models"))

    # ------------------------------------------------------------ modelos

    def detector(self):
        """Qué se puede hacer en esta instalación: ¿hay Ultralytics y pesos?"""
        installed = _has_ultralytics()
        weights = sorted(p.name for p in self.models_dir.glob("*.pt")) if self.models_dir and self.models_dir.is_dir() else []
        chosen = os.environ.get("OBRA_DETECTOR")
        if chosen and chosen not in weights:
            chosen = None
        chosen = chosen or next((w for w in DETECTOR_PREFERENCE if w in weights), None)
        message = None
        if not installed:
            message = ("Este servidor no tiene el detector instalado. Arráncalo con compose.detection.yaml "
                       "(ver docs/obras.md); lo demás funciona igual.")
        elif not chosen:
            message = (f"No encontré los pesos de SiteSense ({DETECTOR_PREFERENCE[0]}) en la carpeta de modelos. "
                       "Cópialos ahí o indica otro archivo con OBRA_DETECTOR.")
        return {"installed": installed, "weights": weights, "model": chosen,
                "coco_model": COCO_MODEL if COCO_MODEL in weights else None,
                "ready": installed and bool(chosen), "message": message}

    # ------------------------------------------------------------ registro de obras

    def folder(self, slug):
        if not isinstance(slug, str) or not SLUG.match(slug):
            raise KeyError(slug)
        path = self.base / slug
        if not (path / "obra.json").is_file():
            raise KeyError(slug)
        return path

    def config_path(self, slug):
        return self.folder(slug) / "config.json"

    def config(self, slug):
        return settings(self.config_path(slug))

    def job(self, slug):
        value = read_json(self.folder(slug) / "trabajo.json")
        if value and value.get("estado") in ("en_cola", "corriendo") and self._running != slug:
            # El servidor se reinició a mitad de camino: lo ya hecho quedó guardado.
            value["estado"] = "interrumpido"
            value["mensaje"] = "El análisis se interrumpió (se reinició el programa). Pulsa «Analizar» para seguir donde quedó."
        return value

    def summary(self, slug):
        obra = read_json(self.folder(slug) / "obra.json")
        c = self.config(slug)
        inv = read_json(c["out"] / "inventory.json", {})
        run = read_json(c["out"] / "run.json", {})
        return {**obra, "url": f"/obras/{slug}/", "fotos": (inv.get("summary") or {}).get("images"),
                "analizadas": len(run.get("images", {})), "trabajo": self.job(slug)}

    def list(self):
        items = []
        if self.base.is_dir():
            for path in sorted(self.base.iterdir()):
                try:
                    items.append(self.summary(path.name))
                except (KeyError, ValueError, OSError):
                    continue
        items.sort(key=lambda o: o.get("creada") or "", reverse=True)
        return items

    def cameras(self, slug):
        c = self.config(slug)
        obra = read_json(self.folder(slug) / "obra.json")
        inv = read_json(c["out"] / "inventory.json", {})
        rotation = c.get("camera_rotation") or {}
        groups = defaultdict(list)
        for e in inv.get("entries", []):
            groups[e.get("folder_hint") or "."].append(e)
        result = []
        for camera, items in sorted(groups.items()):
            dated = [e for e in items if e.get("captured_at") or e.get("captured_date")]
            # Foto de muestra: una de media mañana si hay hora, si no la del medio.
            day = [e for e in items if (e.get("captured_at") or "")[11:13] in ("09", "10", "11", "12")]
            pick = (day or items)[len(day or items) // 2]
            zone = (obra.get("zonas") or {}).get(camera)
            result.append({"id": camera, "photos": len(items), "dated": len(dated),
                           "first": min((e.get("captured_date") for e in dated), default=None),
                           "last": max((e.get("captured_date") for e in dated), default=None),
                           "photo_id": pick["id"],
                           "rotation": rotation.get(camera, rotation.get("*", 0)) if isinstance(rotation, dict) else rotation,
                           "zone": zone})
        return result

    def detail(self, slug):
        c = self.config(slug)
        obra = read_json(self.folder(slug) / "obra.json")
        inv = read_json(c["out"] / "inventory.json", {})
        entries = inv.get("entries", [])
        to_analyze = len(thin(entries, obra.get("cada_minutos", 0)))
        return {**self.summary(slug), "inventario": inv.get("summary"), "camaras": self.cameras(slug),
                "por_analizar": to_analyze, "estimado_segundos": round(to_analyze * self.seconds_per_photo(slug)),
                "frecuencias": list(FREQUENCIES), "errores_lectura": len(inv.get("errors", [])),
                "detector": self.detector()}

    def seconds_per_photo(self, slug):
        measured = (read_json(self.folder(slug) / "obra.json") or {}).get("segundos_por_foto")
        return measured or SECONDS_PER_PHOTO

    def update(self, slug, data):
        if self._running == slug:
            raise ValueError("Espera a que termine el análisis (o cancélalo) para cambiar las cámaras.")
        path = self.folder(slug)
        obra = read_json(path / "obra.json")
        config = read_json(path / "config.json")
        if "cada_minutos" in data:
            if data["cada_minutos"] not in FREQUENCIES:
                raise ValueError("Frecuencia no válida.")
            obra["cada_minutos"] = data["cada_minutos"]
        flipped = []
        if "rotaciones" in data:
            cameras = {cam["id"]: cam for cam in self.cameras(slug)}
            rotations = dict(config.get("camera_rotation") or {"*": 0})
            for camera, value in (data["rotaciones"] or {}).items():
                if camera not in cameras or value not in (0, 180) or isinstance(value, bool):
                    raise ValueError("Rotación no válida: usa 0 o 180 para una cámara de la obra.")
                if cameras[camera]["rotation"] != value:
                    flipped.append(camera)
                rotations[camera] = value
            config["camera_rotation"] = rotations
        write_json(path / "config.json", config)
        zones = obra.get("zonas") or {}
        if any(camera in zones for camera in flipped):
            # La zona se dibujó sobre la foto como se veía; al girar la vista se gira con ella.
            for camera in flipped:
                if camera in zones:
                    zones[camera] = [[round(1 - x, 4), round(1 - y, 4)] for x, y in zones[camera]]
            obra["zonas"] = zones
            write_json(path / "obra.json", obra)
            self._write_views(slug, zones)
        else:
            write_json(path / "obra.json", obra)
        return self.detail(slug)

    def save_zones(self, slug, zones):
        """Zonas de obra por cámara, dibujadas en la página sobre la foto tal como se ve."""
        if self._running == slug:
            raise ValueError("Espera a que termine el análisis para guardar zonas.")
        path = self.folder(slug)
        cameras = {cam["id"]: cam for cam in self.cameras(slug)}
        clean = {}
        for camera, points in (zones or {}).items():
            if camera not in cameras:
                raise ValueError("Cámara desconocida.")
            if points is None:
                continue
            if (not isinstance(points, list) or not 3 <= len(points) <= 60
                    or not all(isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                                           and 0 <= v <= 1 for v in p) for p in points)):
                raise ValueError("Cada zona necesita de 3 a 60 puntos dentro de la foto.")
            clean[camera] = [[round(float(x), 4), round(float(y), 4)] for x, y in points]
        obra = read_json(path / "obra.json")
        obra["zonas"] = clean
        write_json(path / "obra.json", obra)
        self._write_views(slug, clean)
        if read_json(self.config(slug)["out"] / "run.json"):
            # Trabajando/parada usa la zona para ignorar lo que se mueve en la calle.
            try:
                self.start(slug, "zonas")
            except ValueError:
                pass  # otra obra está analizando; se recalcula en el próximo «Analizar»
        return self.detail(slug)

    def _write_views(self, slug, clean):
        """Una vista de ``detection_filters`` por cámara, con su zona si la tiene."""
        path = self.folder(slug)
        cameras = {cam["id"]: cam for cam in self.cameras(slug)}
        config = read_json(path / "config.json")
        views = []
        # La carpeta raíz («.») se evalúa al final: su patrón también abarca las subcarpetas.
        for camera in sorted(cameras, key=lambda name: (name == ".", name)):
            view = {"id": camera, "description": f"Cámara {camera}" if camera != "." else "Cámara principal",
                    "path_glob": "*" if camera == "." else f"{camera}/*"}
            if camera in clean:
                view["zone"] = clean[camera]
                view["zone_rotation"] = cameras[camera]["rotation"]
            views.append(view)
        filters = dict(config.get("detection_filters") or DEFAULT_FILTERS)
        filters["views"] = views
        config["detection_filters"] = filters
        from .detection_filters import parse_config
        parse_config(filters)
        write_json(path / "config.json", config)

    # ------------------------------------------------------------ trabajos

    def start(self, slug, plan):
        self.folder(slug)
        if plan not in PLANS:
            raise ValueError("Trabajo desconocido.")
        with self._lock:
            if self._thread and self._thread.is_alive():
                other = read_json(self.base / self._running / "obra.json", {}).get("nombre", self._running)
                raise ValueError(f"Ya hay un análisis en curso en «{other}». Espera a que termine o cancélalo.")
            if plan == "analizar" and not read_json(self.config(slug)["out"] / "inventory.json"):
                raise ValueError("Primero hay que leer la carpeta.")
            steps = list(PLANS[plan])
            job = {"plan": plan, "estado": "en_cola", "inicio": now(), "fin": None, "mensaje": None,
                   "pasos": [{"id": s, "titulo": STEP_LABELS[s], "estado": "pendiente", "hechos": 0, "total": None,
                              "nota": None} for s in steps]}
            write_json(self.folder(slug) / "trabajo.json", job)
            self._cancel.clear()
            self._running = slug
            self._thread = threading.Thread(target=self._run, args=(slug, job), daemon=True, name=f"obra-{slug}")
            self._thread.start()
        return job

    def cancel(self, slug):
        if self._running != slug:
            raise ValueError("No hay un análisis en curso en esta obra.")
        self._cancel.set()
        return {"cancelando": slug}

    def wait(self, timeout=30):
        """Para las pruebas: espera a que termine el trabajo en curso."""
        thread = self._thread
        if thread:
            thread.join(timeout)
        return not (thread and thread.is_alive())

    def _run(self, slug, job):
        path = self.folder(slug)
        last_write = [0.0]

        def save(force=False):
            if force or time.monotonic() - last_write[0] > 0.7:
                write_json(path / "trabajo.json", job)
                last_write[0] = time.monotonic()

        def check():
            if self._cancel.is_set():
                raise Cancelled()

        job["estado"] = "corriendo"
        save(True)
        try:
            for step in job["pasos"]:
                check()
                step["estado"] = "corriendo"
                step["inicio"] = time.monotonic()
                save(True)

                def progress(done, total=None, step=step):
                    step["hechos"], step["total"] = done, total
                    started = step["inicio"]
                    if total and done:
                        step["restante_segundos"] = round((time.monotonic() - started) / done * (total - done))
                    save()
                    check()

                note = getattr(self, f"_step_{step['id']}")(slug, progress)
                step.pop("inicio", None)
                step["estado"] = "omitido" if note and note.startswith("Omitido") else "listo"
                step["nota"] = note
                step["restante_segundos"] = 0
                save(True)
            job["estado"] = "listo"
            job["mensaje"] = "Listo. Abre la obra para ver la línea de tiempo y los resúmenes."
        except Cancelled:
            job["estado"] = "cancelado"
            job["mensaje"] = "Cancelado. Lo ya analizado quedó guardado; «Analizar» sigue donde quedó."
        except Exception as exc:  # noqa: BLE001 - el error se muestra en la página
            job["estado"] = "error"
            job["mensaje"] = str(exc) or exc.__class__.__name__
        finally:
            for step in job["pasos"]:
                step.pop("inicio", None)
                if step["estado"] == "corriendo":
                    step["estado"] = "detenido"
            job["fin"] = now()
            write_json(path / "trabajo.json", job)
            self._running = None

    # Cada paso devuelve una nota corta para la página (o None).

    def _step_inventario(self, slug, progress):
        from .inventory import scan
        c = self.config(slug)
        value = scan(c, progress=lambda n: progress(n))
        s = value["summary"]
        if not s["images"]:
            raise ValueError("No se encontraron fotos en la carpeta.")
        note = f"{s['images']} fotos en {s['folders']} {'cámara' if s['folders'] == 1 else 'cámaras'}"
        if s["undated"]:
            note += f"; {s['undated']} sin fecha ni hora (ni en el nombre ni en la cámara)"
        return note + "."

    def _step_calidad(self, slug, progress):
        from .quality import assess
        c = self.config(slug)
        entries = read_json(c["out"] / "inventory.json", {}).get("entries", [])
        value = assess(c, entries, progress)
        s = value["summary"]
        return f"{s['invalid']} de {s['photos']} fotos quedan fuera (oscuras, borrosas o con la cámara movida)."

    def _step_deteccion(self, slug, progress):
        detector = self.detector()
        if not detector["ready"]:
            raise ValueError(detector["message"])
        c = self.config(slug)
        obra = read_json(self.folder(slug) / "obra.json")
        started = time.monotonic()
        result = detect_all(c, self.models_dir / detector["model"], obra.get("cada_minutos", 0), progress,
                            self._cancel.is_set)
        if result["new"]:
            obra = read_json(self.folder(slug) / "obra.json")
            obra["segundos_por_foto"] = round((time.monotonic() - started) / result["new"], 2)
            write_json(self.folder(slug) / "obra.json", obra)
        if self._cancel.is_set():
            raise Cancelled()
        note = f"{result['photos']} fotos analizadas: {result['with_machines']} con maquinaria"
        if result["failed"]:
            note += f"; {result['failed']} no se pudieron leer"
        return note + "."

    def _step_vehiculos(self, slug, progress):
        detector = self.detector()
        if not detector["coco_model"]:
            return f"Omitido: falta {COCO_MODEL} en la carpeta de modelos (opcional)."
        from .passing_vehicles import MAX_PHOTOS, detect
        c = self.config(slug)
        photos = len(read_json(c["out"] / "run.json", {}).get("images", {}))
        if photos > MAX_PHOTOS:
            return f"Omitido: son {photos} fotos y la capa admite hasta {MAX_PHOTOS}. Elige analizar menos fotos por hora."

        def log(line):
            match = re.match(r"(\d+) de (\d+)", line)
            if match:
                progress(int(match.group(1)), int(match.group(2)))
        result = detect(c, self.models_dir / COCO_MODEL, scope="muestra", log=log)
        return f"{sum(result['vehicles'].values())} vehículos de paso en {result['photos']} fotos."

    def _step_trabajo(self, slug, progress):
        from .work_state import compute
        c = self.config(slug)
        if not read_json(c["out"] / "run.json"):
            return "Omitido: todavía no hay detecciones."
        value = compute(c)
        counts = value["boxes"]
        return (f"{counts.get('trabajando', 0)} detecciones trabajando, {counts.get('parada', 0)} paradas, "
                f"{counts.get('sin_dato', 0)} sin fotos vecinas para comparar.")


def detect_all(c, model_path, minutes, progress=None, cancelled=None):
    """Detección automática de toda la obra: fotos útiles, una cada ``minutes`` por cámara.

    Escribe ``sample.json``, la revisión y ``run.json`` con el mismo formato de ``obra detect``,
    marcados como análisis automático (sin inspección humana), para que el visor, el resumen
    diario, el mapa de calor y el informe semanal funcionen igual que con una muestra revisada.
    """
    from .analysis import camera_rotations, fingerprint, predict_photo
    from .quality import invalid_ids
    from .sources import open_source
    from .storage import digest

    entries = read_json(c["out"] / "inventory.json", {}).get("entries", [])
    excluded = invalid_ids(c, entries)
    useful = [e for e in entries if e["id"] not in excluded]
    selected = thin(useful, minutes)
    selected.sort(key=lambda e: (e["captured_at"] or (e["captured_date"] + "T~" if e["captured_date"] else "~"), e["path"]))
    if not selected:
        raise ValueError("No quedaron fotos útiles para analizar: todas salieron oscuras, borrosas o con la cámara movida.")
    from ultralytics import YOLO
    model = YOLO(str(model_path))
    if model.task != "detect":
        raise ValueError("Los pesos deben ser de detección de objetos con cajas rectangulares.")
    labels = class_mapping(model.names.values())
    if not labels:
        raise ValueError(f"Los pesos no tienen dragas ni vagonetas. Clases disponibles: {list(model.names.values())}")
    names = [n for n in ("vagoneta", "draga") if n in labels]
    aliases = {n: labels[n] for n in names if labels[n] != n}
    class_ids = {index: next(n for n in names if labels[n] == label)
                 for index, label in model.names.items() if label in labels.values()}
    rotations = camera_rotations(c, selected)
    import ultralytics
    selection = {"class": names[0]} if len(names) == 1 else {"classes": sorted(names)}
    confidence, imgsz = .25, 640
    params = {"weights_sha256": digest(model_path), "weights_name": model_path.name, **selection,
              "confidence": confidence, "imgsz": imgsz, "device": "cpu", "ultralytics": ultralytics.__version__,
              "pipeline": 3}
    distinct = set(rotations.values())
    mixed = len(distinct) > 1
    if mixed:
        params["rotation"] = "por-camara"
        params["rotation_by_camera"] = {e.get("folder_hint"): rotations[e["id"]] for e in selected}
    else:
        params["rotation"] = distinct.pop()
    if aliases:
        params["model_class_names"] = aliases
    signature = fingerprint(params)
    sample_id = fingerprint(["automatico", minutes] + [(e["id"], source_key(e), e["captured_at"]) for e in selected])
    write_json(c["out"] / "sample.json", {
        "id": sample_id, "created_at": now(), "automatic": True,
        "selection": f"Análisis automático: fotos útiles, {'todas' if not minutes else f'una cada {minutes} min por cámara'}.",
        "entries": selected})
    review_path = c["out"] / "reviews" / f"{sample_id}.json"
    review = read_json(review_path) or {"sample_id": sample_id, "images": {}, "views": {}}
    review.update({"target_class": None, "target_classes": names, "automatic": True,
                   "selection_reason": "Análisis automático de una obra nueva desde la página. Sin inspección humana: "
                                       "las métricas de precisión solo valen con fotos anotadas."})
    if aliases:
        review["model_class_names"] = aliases
    else:
        review.pop("model_class_names", None)
    write_json(review_path, review)
    run = {"signature": signature, "sample_id": sample_id, "parameters": params, "processed_at": now(),
           "automatic": True, "images": {}, "failed": []}
    new = 0
    for n, e in enumerate(selected, 1):
        if cancelled and cancelled():
            break
        rotation = rotations[e["id"]]
        name = f"{source_key(e)}-r{rotation}.json" if mixed else f"{source_key(e)}.json"
        cache = c["out"] / "detections" / signature / name
        try:
            with open_source(c, e) as (source, actual_sha):
                result = read_json(cache)
                if result and result.get("source_sha256") != actual_sha:
                    result = None
                if result is None:
                    result = predict_photo(model, source, actual_sha, e, rotation, class_ids, confidence, imgsz)
                    write_json(cache, result)
                    new += 1
        except (OSError, ValueError) as exc:
            run["failed"].append({"image_id": e["id"], "path": e["path"], "error": str(exc)})
            continue
        run["images"][e["id"]] = result
        if progress and (n % 5 == 0 or n == len(selected)):
            # Se guarda a medida que avanza: si se corta, el visor ya muestra lo hecho.
            if n % 100 == 0:
                write_json(c["out"] / "run.json", run)
            progress(n, len(selected))
    write_json(c["out"] / "run.json", run)
    with_machines = sum(1 for r in run["images"].values() if r.get("boxes"))
    return {"photos": len(run["images"]), "new": new, "failed": len(run["failed"]), "with_machines": with_machines,
            "signature": signature}
