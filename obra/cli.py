import argparse
import json
import os
import sys
from pathlib import Path

from .analysis import associate, detect, inventory, prepare_sample
from .inventory import scan
from .storage import read_json, settings


def main():
    parser = argparse.ArgumentParser(description="Obra en el Tiempo — procesamiento local incremental")
    parser.add_argument("--config", default=os.environ.get("OBRA_CONFIG", "config.local.json"))
    sub = parser.add_subparsers(dest="command", required=True)
    inv = sub.add_parser("inventory", help="Recorrer la fuente, comparar control.csv y cachear SHA-256")
    inv.add_argument("--rehash", action="store_true")
    drive = sub.add_parser("drive-index", help="Importar solo referencias de Drive; sin descargar fotografías")
    drive.add_argument("--manifest", type=Path, required=True)
    quality = sub.add_parser("quality", help="Marcar fotos oscuras, borrosas o con la cámara movida (contra la vista de referencia de su tramo) antes de muestrear")
    quality.add_argument("--scope", choices=("inventory", "sample"), default="inventory")
    sample = sub.add_parser("sample", help="Preparar una muestra sin sobrescribir revisiones")
    sample.add_argument("--limit", type=int, default=12)
    det = sub.add_parser("detect", help="Inferencia CPU con pesos locales y clases elegidas tras inspección")
    det.add_argument("--model", type=Path, required=True)
    det.add_argument("--confidence", type=float, default=.25)
    det.add_argument("--imgsz", type=int, default=640, help="Tamaño de entrada, múltiplo de 32")
    det.add_argument("--rotation",type=int,choices=(0,180),default=None,help="Rotar solo la inferencia; cajas devueltas a las coordenadas originales. Sin este valor se usa camera_rotation de la configuración")
    dataset = sub.add_parser("detection-dataset", help="Exportar cajas revisadas de vagonetas y dragas para entrenar YOLO")
    dataset.add_argument("--manifest", type=Path, required=True)
    dataset.add_argument("--output", type=Path, required=True)
    validation = sub.add_parser("detection-validate", help="Medir AP por clase sobre la partición test exportada")
    validation.add_argument("--model", type=Path, required=True)
    validation.add_argument("--dataset", type=Path, required=True)
    validation.add_argument("--report", type=Path, required=True)
    validation.add_argument("--imgsz", type=int, default=640)
    validation.add_argument("--compare-grayscale", action="store_true")
    queue = sub.add_parser("review-queue", help="Armar un lote de fotos sin etiquetar, elegidas por duda, desacuerdo entre modelos y vecinas, y pre-etiquetadas para la revisión rápida")
    queue.add_argument("--model", action="append", required=True, metavar="NOMBRE=RUTA.pt", help="Modelo para pre-etiquetar; se repite (lo normal: sitesense=… y obra-real=…). El primero es la referencia")
    queue.add_argument("--size", type=int, default=100, help="Fotos por lote (por omisión, 100)")
    queue.add_argument("--pool", type=int, help="Candidatas a puntuar (por omisión, 5 veces el lote)")
    queue.add_argument("--per-day", type=int, default=4, help="Candidatas por cámara y día, espaciadas en el día, para tener vecinas")
    queue.add_argument("--frozen-test", type=Path, action="append", help="Lista del conjunto de prueba congelado (.txt con rutas, id o SHA-256, o un manifiesto .json); se repite. También review_queue.frozen_test en la configuración")
    queue.add_argument("--exclude", type=Path, action="append", help="Fotos ya etiquetadas en otro lado (mismo formato); se repite")
    queue.add_argument("--dino", type=Path, help="ONNX de DINOv2 Small para agrupar vistas; sin él se usa la huella dHash")
    queue.add_argument("--confidence", type=float, default=.15, help="Confianza mínima de las predicciones guardadas")
    queue.add_argument("--band", type=float, nargs=2, default=(.3, .6), metavar=("BAJA", "ALTA"), help="Franja de confianza dudosa")
    queue.add_argument("--negatives", type=float, default=.1, help="Parte del lote reservada a fotos vacías")
    queue.add_argument("--window-hours", type=float, default=3.0, help="Ventana para comparar con las fotos vecinas")
    queue.add_argument("--imgsz", type=int, default=640)
    queue.add_argument("--seed", type=int, default=2026)
    queue.add_argument("--reserve-gb", type=float, default=2.0, help="No crear el lote si el disco quedaría con menos de esto libre")
    queue.add_argument("--dry-run", action="store_true", help="Solo contar candidatas y estimar el disco, sin correr modelos")
    review_manifest = sub.add_parser("review-manifest", help="Escribir el manifiesto de detection-dataset con las fotos revisadas en la cola")
    review_manifest.add_argument("--output", type=Path, required=True)
    review_manifest.add_argument("--merge", type=Path, action="append", default=[], help="Otro manifiesto que se suma (por ejemplo, el de las 271 fotos o el de prueba congelado); se repite")
    review_manifest.add_argument("--val-fraction", type=float, default=.15)
    review_manifest.add_argument("--frozen-test", type=Path, action="append")
    index = sub.add_parser("reid-index", help="Indexar recortes de dragas para búsqueda visual")
    index.add_argument("--model", type=Path, required=True)
    sub.add_parser("unit-tracks", help="Seguir cada draga en fotos seguidas de la misma cámara (estancias)")
    sub.add_parser("reid-colors", help="Calcular la firma de color de cada draga (no necesita modelo)")
    unit_eval = sub.add_parser("unit-evaluate", help="Medir «misma máquina» (estancias y color) contra una referencia etiquetada a mano")
    unit_eval.add_argument("--reference", type=Path, required=True, help="Referencia con unit_id (o no-es-maquina) por detección")
    reid_eval = sub.add_parser("reid-evaluate", help="Medir top-k, mAP y confusiones del buscador de dragas con una referencia de identidad")
    reid_mode = reid_eval.add_mutually_exclusive_group(required=True)
    reid_mode.add_argument("--reference", type=Path, help="Referencia de identidad con unit_id y evidence")
    reid_mode.add_argument("--template", type=Path, help="Crear una plantilla con las dragas de la corrida activa")
    reid_eval.add_argument("--ranking", choices=["forma", "color", "mixto"], default="forma",
                           help="Qué ordena los candidatos: forma (DINOv2, por defecto), color o mixto")
    daily = sub.add_parser("daily-report", help="Resumen diario por obra: horas con draga, vagonetas, fotos y cámara caída")
    daily.add_argument("--obra-config", type=Path, action="append", help="Configuración de cada obra; se repite. Por defecto, --config")
    daily.add_argument("--date", help="Un solo día, AAAA-MM-DD")
    daily.add_argument("--from", dest="date_from", help="Primer día, AAAA-MM-DD")
    daily.add_argument("--to", dest="date_to", help="Último día, AAAA-MM-DD")
    daily.add_argument("--camera-down-hours", type=float, help="Horas de luz sin fotos para avisar de cámara caída")
    daily.add_argument("--output", type=Path, help="Carpeta donde escribir resumen-diario.md y .csv")
    daily.add_argument("--include-filtered", action="store_true", help="Contar también las cajas que descarta detection_filters")
    weekly = sub.add_parser("weekly-report", help="Informe semanal por obra en HTML imprimible: línea de tiempo, resumen diario, trabajando/parada y mapa de calor")
    weekly.add_argument("--obra-config", type=Path, action="append", help="Configuración de cada obra; se repite. Por defecto, --config")
    weekly_when = weekly.add_mutually_exclusive_group()
    weekly_when.add_argument("--week", help="Semana AAAA-Www (2026-W03) o cualquier fecha AAAA-MM-DD de esa semana. Por defecto, la de la foto más reciente")
    weekly_when.add_argument("--all-weeks", action="store_true", help="Un informe por cada semana con fotos")
    weekly.add_argument("--output", type=Path, help="Carpeta de salida (por omisión, resultados/informes-semanales)")
    weekly.add_argument("--include-filtered", action="store_true", help="Contar también las cajas que descarta detection_filters")
    sub.add_parser("work-state", help="Estimar si cada draga detectada trabaja o está parada comparando fotos seguidas de la misma cámara")
    heat = sub.add_parser("heatmap", help="Mapa de calor de uso del terreno: dónde se pararon dragas y vagonetas")
    heat.add_argument("--from", dest="date_from", help="Primer día, AAAA-MM-DD")
    heat.add_argument("--to", dest="date_to", help="Último día, AAAA-MM-DD")
    heat.add_argument("--class", dest="classes", action="append", choices=("draga", "vagoneta"), help="Solo esta clase; se repite. Por defecto, ambas")
    heat.add_argument("--view", help="Vista de cámara de detection_filters. Por defecto, la que tiene más fotos")
    heat.add_argument("--rotation", type=int, choices=(0, 180), help="Girar la imagen final; por defecto, el giro de la detección")
    heat.add_argument("--include-filtered", action="store_true", help="Contar también las cajas que descarta detection_filters")
    heat.add_argument("--output", type=Path, help="Carpeta del PNG y el JSON (por omisión, resultados/mapas-calor)")
    lapse = sub.add_parser("timelapse", help="Video timelapse MP4 de una vista con las fotos útiles, por partes para cuidar el disco")
    lapse.add_argument("--from", dest="date_from", help="Primer día, AAAA-MM-DD")
    lapse.add_argument("--to", dest="date_to", help="Último día, AAAA-MM-DD")
    lapse.add_argument("--view", help="Vista de detection_filters o carpeta de cámara. Por defecto, la que tiene más fotos útiles")
    lapse.add_argument("--fps", type=int, help="Fotos por segundo de video (por omisión 8)")
    lapse.add_argument("--every-minutes", type=float, help="Dejar al menos estos minutos entre fotos para acortar el video")
    lapse.add_argument("--max-frames", type=int, help="Máximo de cuadros; reparte las fotos parejo en el rango")
    lapse.add_argument("--width", type=int, help="Ancho del video en píxeles (por omisión 1280; nunca agranda)")
    lapse.add_argument("--part-frames", type=int, help="Cuadros por parte (por omisión 480 = 1 min a 8 fps)")
    lapse.add_argument("--min-free-mb", type=int, help="Espacio libre que debe quedar en disco (por omisión 500 MB)")
    lapse.add_argument("--boxes", action="store_true", help="Dibujar las cajas de draga y vagoneta")
    lapse.add_argument("--work-state", action="store_true", help="Mostrar si la draga trabaja o está parada (incluye --boxes)")
    lapse.add_argument("--class", dest="classes", action="append", choices=("draga", "vagoneta"), help="Solo estas cajas; se repite")
    lapse.add_argument("--include-filtered", action="store_true", help="Dibujar también las cajas que descarta detection_filters")
    lapse.add_argument("--include-night", action="store_true", help="Incluir fotos de noche")
    lapse.add_argument("--only-machines", action="store_true", help="Solo fotos con maquinaria detectada")
    lapse.add_argument("--rotation", type=int, choices=(0, 180), help="Forzar el giro; por defecto, el de cada cámara")
    lapse.add_argument("--join", action="store_true", help="Unir las partes en un solo MP4 al final (sin recodificar) y borrar las partes")
    lapse.add_argument("--dry-run", action="store_true", help="Solo mostrar cuántas fotos entran, la duración y el tamaño estimado")
    assoc = sub.add_parser("associate")
    assoc.add_argument("--max-minutes", type=float, default=30)
    sub.add_parser("report")
    sub.add_parser("multicamera",help="Generar hipótesis entre cámaras verificadas")
    filters = sub.add_parser("detection-filter-report", help="Medir qué descarta el filtro de zonas y tiempo, y su efecto en precisión")
    filters.add_argument("--report", type=Path, help="Guardar el informe completo en este JSON (por omisión, en la carpeta de resultados)")
    backup = sub.add_parser("backup", help="Respaldar la carpeta de resultados (revisiones, índices, zonas) en un .tar.gz, sin fotos ni pesos")
    backup.add_argument("--output", type=Path, required=True, help="Carpeta donde dejar el respaldo, o ruta terminada en .tar.gz")
    backup.add_argument("--data", type=Path, help="Carpeta a respaldar; por omisión, output_dir de --config (/data en Docker)")
    backup.add_argument("--dry-run", action="store_true", help="Solo mostrar tamaño y espacio libre, sin escribir")
    backup.add_argument("--yes", action="store_true", help="Escribir aunque pase de --limit-gb")
    backup.add_argument("--limit-gb", type=float, default=2.0, help="Pedir --yes si el respaldo sin comprimir pasa de esto")
    backup.add_argument("--reserve-gb", type=float, default=1.0, help="No escribir si el disco quedaría con menos de esto libre")
    restore = sub.add_parser("restore", help="Verificar y restaurar un respaldo hecho con obra backup")
    restore.add_argument("archive", type=Path, help="Archivo .tar.gz del respaldo")
    restore.add_argument("--data", type=Path, help="Carpeta destino; por omisión, output_dir de --config (/data en Docker)")
    restore.add_argument("--dry-run", action="store_true", help="Solo verificar manifiesto y SHA-256, sin escribir")
    restore.add_argument("--replace", action="store_true", help="Reemplazar archivos distintos que ya existan (se guarda copia aparte)")
    passing = sub.add_parser("passing-vehicles", help="Capa auxiliar «vehículo de paso»: carros, camiones, buses y motos con YOLO11n COCO, aparte de la maquinaria")
    passing.add_argument("--model", type=Path, required=True, help="Pesos COCO locales, por ejemplo /models/yolo11n.pt")
    passing.add_argument("--confidence", type=float, default=.25)
    passing.add_argument("--imgsz", type=int, default=640, help="Tamaño de entrada, múltiplo de 32")
    passing.add_argument("--rotation", type=int, choices=(0, 180), help="Por omisión, el mismo giro de la detección de maquinaria")
    passing.add_argument("--class", dest="classes", action="append", help="Clase COCO; se repite. Por omisión: car, truck, bus, motorcycle")
    passing.add_argument("--scope", choices=("vecinas", "muestra", "todo"), default="vecinas",
                         help="vecinas: la muestra y las fotos que compara work-state (por omisión); muestra; todo el inventario")
    backhoe = sub.add_parser("backhoe-layer", help="Capa «retroexcavadora» del modelo reentrenado sobre las fotos de la corrida activa (veto de dragas dudosas)")
    backhoe.add_argument("--model", type=Path, required=True, help="Pesos locales del modelo reentrenado, por ejemplo /models/obra-real.pt")
    backhoe.add_argument("--confidence", type=float, default=.10,
                         help="Confianza mínima que se guarda (baja, para poder medir umbrales). El veto usa detection_filters.backhoe_veto.min_confidence")
    backhoe.add_argument("--imgsz", type=int, default=640, help="Tamaño de entrada, múltiplo de 32")
    veto_sweep = sub.add_parser("backhoe-veto-sweep", help="Mide precisión y exhaustividad de draga con varios umbrales del veto de retroexcavadoras")
    veto_sweep.add_argument("--threshold", dest="thresholds", type=float, action="append",
                            help="Umbral a probar; se repite. Por omisión: 0,3 a 0,9 de 0,1 en 0,1")
    veto_sweep.add_argument("--labels", type=Path,
                            help="Manifiesto con anotaciones completas (prueba congelada). Por omisión: anotaciones de la muestra")
    veto_sweep.add_argument("--iou", type=float, help="Solape mínimo draga-retroexcavadora (por omisión, 0,5)")
    veto_sweep.add_argument("--report", type=Path, help="Dónde guardar el JSON (por omisión: results/backhoe-veto-sweep.json)")
    args = parser.parse_args()
    try:
        if args.command == "detection-validate":
            from .detection_dataset import validate_dataset
            result = validate_dataset(args.model, args.dataset, args.report, args.imgsz, args.compare_grayscale)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return
        if args.command == "daily-report":
            from .daily_report import run_cli
            first, last = (args.date, args.date) if args.date else (args.date_from, args.date_to)
            result = run_cli(args.obra_config or [args.config], first, last, args.camera_down_hours, args.output,
                             args.include_filtered)
            if result["markdown"] is not None:
                print(result["markdown"])
                return
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return
        if args.command == "weekly-report":
            from .weekly_report import run_cli as weekly_cli
            result = weekly_cli(args.obra_config or [args.config], args.week, args.output, args.include_filtered,
                                args.all_weeks)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return
        if args.command in ("backup", "restore"):
            from .backup import create, restore
            log = lambda line: print(line, file=sys.stderr)
            config = Path(args.config).resolve()  # solo output_dir: no hace falta la fuente de fotos
            data = args.data or config.parent / read_json(config, {}).get("output_dir", "data")
            if args.command == "backup":
                result = create(data, args.output, dry_run=args.dry_run, yes=args.yes, limit_gb=args.limit_gb,
                                reserve_gb=args.reserve_gb, log=log)
            else:
                result = restore(args.archive, data, dry_run=args.dry_run, replace=args.replace, log=log)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return
        c = settings(args.config, require_source=True)
        if args.command == "inventory":
            if c.get("source_type") != "local":
                raise ValueError("Usa drive-index para importar referencias sin descargar la carpeta.")
            value = scan(c, args.rehash)
            result = {"summary": value["summary"], "errors": value["errors"]}
        elif args.command == "drive-index":
            from .drive import index_references
            value = index_references(c, read_json(args.manifest, {}))
            result = {"summary": value["summary"], "scope": value["scope"], "source": value["source_name"]}
        elif args.command == "quality":
            from .analysis import sample_context
            from .quality import assess
            entries = sample_context(c)[0]["entries"] if args.scope == "sample" else inventory(c)["entries"]
            if not entries:
                raise ValueError("Primero genera un inventario con fotografías.")
            value = assess(c, entries)
            result = {**value["summary"], "report": str(c["out"] / "quality.json"),
                      "references": {t: r["path"] for t, r in value["references"].items()},
                      "suggested_breaks": value["suggested_breaks"], "warnings": value["warnings"]}
        elif args.command == "sample":
            value = prepare_sample(c, args.limit)
            result = {"sample_id": value["id"], "count": len(value["entries"]), "review": str(c["out"] / "reviews" / f"{value['id']}.json")}
        elif args.command == "detect":
            value = detect(c, args.model, args.confidence, args.rotation, args.imgsz)
            result = {"signature": value["signature"], "images": len(value["images"])}
        elif args.command == "detection-dataset":
            from .detection_dataset import export_dataset
            result = export_dataset(c, read_json(args.manifest, {}), args.output)
        elif args.command == "review-queue":
            from .review_queue import create_batch
            result = create_batch(c, args.model, args.size, args.pool, args.per_day, args.frozen_test, args.exclude or (),
                                  args.dino, args.confidence, args.imgsz, tuple(args.band), args.negatives,
                                  args.window_hours, args.seed, args.reserve_gb, args.dry_run)
        elif args.command == "review-manifest":
            from .review_queue import build_manifest
            from .storage import write_json
            value = build_manifest(c, args.val_fraction, args.merge, args.frozen_test)
            write_json(args.output, value)
            result = {**value["summary"], "manifest": str(args.output)}
        elif args.command == "reid-index":
            from .reid import build_index
            result = build_index(c, args.model)
        elif args.command == "unit-tracks":
            from .reid import current_colors, gallery
            from .unit_tracks import compute as compute_tracks
            run, _ = gallery(c)
            # Solo la firma de color de esta corrida: una vieja casaría ids iguales de otra detección.
            colors, colors_ok = current_colors(c, (run["sample_id"], run["signature"]))
            value = compute_tracks(c, colors["colors"] if colors_ok else None)
            result = {**value["summary"], "report": str(c["out"] / "unit-tracks.json")}
        elif args.command == "unit-evaluate":
            from .unit_eval import evaluate as evaluate_units
            value = evaluate_units(c, read_json(args.reference, {}))
            result = {k: value[k] for k in ("reference", "tracked", "color_verdict")} | {"report": str(c["out"] / "unit-evaluation.json")}
        elif args.command == "reid-colors":
            from .reid import build_color_index
            result = build_color_index(c)
        elif args.command == "reid-evaluate":
            from .reid_eval import evaluate, reference_template
            if args.template:
                print(json.dumps(reference_template(c, args.template), ensure_ascii=False, indent=2))
                return
            value = evaluate(c, read_json(args.reference, {}), args.ranking)
            result = {"ranking": value["ranking"], "metrics": value["metrics"], "cross_day": value["cross_day"], "gallery": value["gallery"],
                      "confusion": value["confusion"], "report": str(c["out"] / ("reid-evaluation.json" if args.ranking == "forma" else f"reid-evaluation-{args.ranking}.json"))}
        elif args.command == "passing-vehicles":
            from .passing_vehicles import detect as detect_passing
            result = detect_passing(c, args.model, args.confidence, args.rotation, args.imgsz, args.classes, args.scope,
                                    log=lambda line: print(line, file=sys.stderr))
        elif args.command == "backhoe-layer":
            from .backhoe_veto import detect as detect_backhoes
            result = detect_backhoes(c, args.model, args.confidence, args.imgsz,
                                     log=lambda line: print(line, file=sys.stderr))
        elif args.command == "backhoe-veto-sweep":
            from .backhoe_veto import DEFAULT_SWEEP, format_sweep, sweep
            from .storage import write_json
            value = sweep(c, args.thresholds or DEFAULT_SWEEP, args.labels, args.iou)
            report = args.report or c["out"] / "backhoe-veto-sweep.json"
            write_json(report, value)
            print(format_sweep(value), file=sys.stderr)
            result = {"photos": value["photos"], "suggested": value["suggested"], "report": str(report)}
        elif args.command == "work-state":
            from .work_state import compute
            value = compute(c)
            result = {"boxes": value["boxes"], "images": len(value["images"]),
                      "auto_gap_minutes": value["auto_gap_minutes"], "parameters": value["parameters"],
                      "file": str(c["out"] / "work-state.json")}
        elif args.command == "heatmap":
            from .heatmap import run_cli
            result = run_cli(c, args.date_from, args.date_to, args.classes, args.view, args.include_filtered,
                             args.output, args.rotation)
        elif args.command == "timelapse":
            from .timelapse import run_cli as run_timelapse
            raw = {"date_from": args.date_from, "date_to": args.date_to, "view": args.view, "fps": args.fps,
                   "every_minutes": args.every_minutes, "max_frames": args.max_frames, "width": args.width,
                   "part_frames": args.part_frames, "min_free_mb": args.min_free_mb, "boxes": args.boxes,
                   "work_state": args.work_state, "classes": args.classes, "include_filtered": args.include_filtered,
                   "include_night": args.include_night, "only_machines": args.only_machines, "rotation": args.rotation}
            result = run_timelapse(c, raw, args.join, args.dry_run, log=lambda line: print(line, file=sys.stderr))
        elif args.command == "associate":
            value = associate(c, args.max_minutes)
            result = {"hypotheses": len(value["links"])}
        elif args.command == "detection-filter-report":
            from .detection_filters import filter_report
            from .storage import write_json
            value = filter_report(c)
            report = args.report or c["out"] / "filter-report.json"
            write_json(report, value)
            result = {"summary": value["summary"], "annotated_images": value["annotated_images"],
                      "before": value["before"], "after": value["after"], "removed_boxes": len(value["removed"]),
                      "report": str(report)}
        elif args.command == "multicamera":
            from .multicamera import generate
            value=generate(c)
            result={"detections":len(value["nodes"]),"proposals":len(value["proposals"]),"notices":value["notices"],"evaluation":value["evaluation"]}
        else:
            from .api import state_for
            state = state_for(c)
            result = {"inventory": inventory(c).get("summary"), "measured": state["metrics"], "limits": "Solo muestra revisada; no generalizable. Multicámara pendiente de verificación."}
            from .storage import write_json
            write_json(c["out"] / "report.json", result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, ImportError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
