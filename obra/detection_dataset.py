"""Materialize reviewed machinery boxes in Ultralytics YOLO format."""

from collections import Counter
from pathlib import Path
from shutil import copytree, rmtree
from tempfile import TemporaryDirectory
from uuid import uuid4

from PIL import Image, ImageOps

from .analysis import inventory
from .sources import open_source
from .storage import digest, write_json

CLASSES = ("vagoneta", "draga")
SPLITS = ("train", "val", "test")
YOLO_CONFIG = (
    "train: images/train\nval: images/val\ntest: images/test\nnames:\n  0: vagoneta\n  1: draga\n"
)


def manifest_classes(manifest):
    """Clases del manifiesto en orden. Sin la clave ``classes`` son las dos del piloto (vagoneta y draga)."""
    classes = manifest.get("classes")
    if classes is None:
        return CLASSES
    if (not isinstance(classes, list) or not classes or len(set(classes)) != len(classes)
            or not all(isinstance(n, str) and n.strip() and ":" not in n for n in classes)):
        raise ValueError("classes debe ser una lista de nombres de clase distintos.")
    return tuple(classes)


def yolo_config(classes, splits=SPLITS):
    lines = [f"{split}: images/{split}" for split in splits]
    return "\n".join([*lines, "names:", *(f"  {i}: {name}" for i, name in enumerate(classes))]) + "\n"


def yolo_label(name, box, classes=CLASSES):
    if (not isinstance(box, list) or len(box) != 4
            or not all(type(v) in (int, float) and 0 <= v <= 1 for v in box)
            or not (box[0] < box[2] and box[1] < box[3])):
        raise ValueError("Las cajas deben ser [x1,y1,x2,y2] normalizadas y tener área positiva.")
    x1, y1, x2, y2 = box
    points = ((x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1)
    return " ".join([str(classes.index(name)), *(format(v, ".12g") for v in points)])


def export_dataset(c, manifest, destination):
    destination = destination.resolve()
    if destination.exists() or (c["root"] and destination.is_relative_to(c["root"])):
        raise ValueError("Indica una carpeta de salida nueva fuera de las fotografías originales.")
    by_path = {}
    for entry in inventory(c)["entries"]:
        by_path.setdefault(entry["path"], []).append(entry)
    classes = manifest_classes(manifest)
    legacy = "classes" not in manifest
    records = manifest.get("images", [])
    if not isinstance(records, list) or not records:
        raise ValueError("El manifiesto debe contener imágenes anotadas.")

    groups, used_ids, hashes = {}, set(), set()
    counts = {split: Counter({name: 0 for name in (*classes, "images", "negatives")}) for split in SPLITS}
    prepared = []
    for record in records:
        path, split, group = (record.get(key) for key in ("path", "split", "group"))
        entries = by_path.get(path, [])
        boxes = record.get("boxes_by_class")
        sha = record.get("source_sha256")
        if (len(entries) != 1 or split not in SPLITS or not isinstance(group, str) or not group.strip()
                or record.get("complete") is not True or not isinstance(boxes, dict) or set(boxes) != set(classes)
                or not isinstance(sha, str) or len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha)):
            raise ValueError(f"Referencia, partición o anotación incompleta: {path}")
        if entries[0]["id"] in used_ids or sha in hashes:
            raise ValueError(f"Fotografía repetida: {path}")
        if groups.setdefault(group, split) != split:
            raise ValueError(f"El grupo {group} aparece en más de una partición.")
        used_ids.add(entries[0]["id"])
        hashes.add(sha)
        lines = []
        for name in classes:
            values = boxes[name]
            if not isinstance(values, list):
                raise ValueError(f"Las cajas de {name} deben ser una lista: {path}")
            counts[split][name] += len(values)
            lines.extend(yolo_label(name, box, classes) for box in values)
        counts[split]["images"] += 1
        counts[split]["negatives"] += not lines
        prepared.append((entries[0], split, sha, lines))
    warnings = []
    if legacy:
        for split, count in counts.items():
            if any(not count[name] for name in classes):
                raise ValueError(f"La partición {split} necesita ejemplos anotados de ambas clases.")
        splits = SPLITS
    else:
        # Con varias clases el conjunto de prueba puede venir aparte (prueba congelada); train y val son obligatorios.
        splits = tuple(split for split in SPLITS if counts[split]["images"])
        if not {"train", "val"} <= set(splits):
            raise ValueError("El manifiesto necesita fotos en train y en val.")
        if not counts["train"]["images"] or any(not counts["train"][name] for name in classes):
            warnings.extend(f"train no tiene cajas de {name}" for name in classes if not counts["train"][name])

    destination.parent.mkdir(parents=True, exist_ok=True)
    dataset = destination.parent / f".dataset-{uuid4().hex}"
    dataset.mkdir()
    try:
        for split in splits:
            (dataset / "images" / split).mkdir(parents=True)
            (dataset / "labels" / split).mkdir(parents=True)
        for entry, split, sha, lines in prepared:
            with open_source(c, entry) as (source, source_sha):
                actual = digest(source) if isinstance(source, Path) else source_sha
                if sha != actual:
                    raise ValueError(f"La fotografía cambió desde el etiquetado: {entry['path']}")
                with Image.open(source) as raw:
                    image = ImageOps.exif_transpose(raw).convert("RGB")
                    image.save(dataset / "images" / split / f"{entry['id']}.png")
                label = dataset / "labels" / split / f"{entry['id']}.txt"
                label.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
        (dataset / "data.yaml").write_text(YOLO_CONFIG if legacy else yolo_config(classes, splits), encoding="utf-8")
        write_json(dataset / "manifest.json", manifest)
        write_json(dataset / "counts.json", counts)
        dataset.rename(destination)
    finally:
        if dataset.exists():
            rmtree(dataset)
    result = {"dataset": str(destination / "data.yaml"), "splits": counts}
    if not legacy:
        result["classes"] = list(classes)
        result["warnings"] = warnings
    return result


def validate_dataset(model_path, dataset, report, imgsz=640, compare_grayscale=False):
    from ultralytics import YOLO, __version__

    from .storage import read_json

    if not model_path.is_file() or model_path.suffix != ".pt":
        raise ValueError("Indica pesos locales de detección en formato .pt.")
    if imgsz < 32 or imgsz % 32:
        raise ValueError("imgsz debe ser un múltiplo positivo de 32.")
    config = (dataset / "data.yaml").resolve()
    manifest_file = dataset / "manifest.json"
    counts_file = dataset / "counts.json"
    if not all(path.is_file() for path in (config, manifest_file, counts_file)):
        raise ValueError("Indica una carpeta creada con detection-dataset.")
    classes = manifest_classes(read_json(manifest_file, {}))
    model = YOLO(str(model_path))
    if model.task != "detect" or tuple(model.names.values()) != classes:
        raise ValueError(f"Los pesos deben detectar {', '.join(classes)} en el orden del dataset exportado.")
    result = {
        "split": "test", "weights_name": model_path.name, "weights_sha256": digest(model_path),
        "manifest_sha256": digest(manifest_file), "counts": read_json(counts_file)["test"],
        "imgsz": imgsz, "device": "cpu", "ultralytics": __version__,
    }

    with TemporaryDirectory() as tmp:
        workspace = Path(tmp)

        def measure(data):
            value = model.val(data=str(data), split="test", imgsz=imgsz, device="cpu", workers=0,
                              batch=8, plots=False, project=str(workspace), verbose=False).box
            by_class = {}
            for i, class_id in enumerate(value.ap_class_index):
                by_class[classes[int(class_id)]] = {"ap50": float(value.ap50[i]), "ap50_95": float(value.ap[i])}
            return {"map50": float(value.map50), "map50_95": float(value.map), "by_class": by_class}

        result["color"] = measure(config)
        if compare_grayscale:
            gray = workspace / "grayscale"
            copytree(dataset / "labels" / "test", gray / "labels" / "test")
            # The validator requires a train and val path in the YAML, but evaluates only test.
            (gray / "images" / "test").mkdir(parents=True)
            for source in (dataset / "images" / "test").glob("*.png"):
                with Image.open(source) as image:
                    ImageOps.grayscale(image).convert("RGB").save(gray / "images" / "test" / source.name)
            names = "".join(f"  {i}: {name}\n" for i, name in enumerate(classes))
            (gray / "data.yaml").write_text(
                f"train: images/test\nval: images/test\ntest: images/test\nnames:\n{names}", encoding="utf-8")
            result["grayscale"] = measure(gray / "data.yaml")
    write_json(report, result)
    return result
