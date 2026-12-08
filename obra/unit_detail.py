"""Detalle marcado: la persona marca algo único de una draga y se busca en las otras fotos.

Un número económico, una calcomanía, un golpe o un parche de pintura distinguen a una unidad
de otra igual. El sistema no adivina cuál es ese detalle: lo marca una persona una vez, en
el recorte de la draga. Después se busca en las demás dragas de la colección y se muestran
los lugares donde aparece, recortados al lado del original, para que la persona confirme.
Solo esa confirmación (con el detalle como evidencia y un identificador de unidad) produce
«Misma unidad confirmada».

Búsqueda: correlación cruzada normalizada (NCC) en gris, a varias escalas, dentro del recorte
de cada draga (orientado como la máquina, también con cámaras invertidas). Se exige además
que el color medio del lugar encontrado se parezca al del detalle. Funciona bien con la misma
cámara o vistas parecidas; con otro ángulo de vista el detalle puede no encontrarse, y eso
se informa como «no encontrado», no como «otra unidad».
"""
import math

from .color_signature import _srgb_to_lab
from .reid import _load, gallery
from .storage import now, read_json, write_json
from .analysis import image_rotation

SCALES = (.45, .55, .67, .8, 1.0, 1.2, 1.45, 1.75, 2.1)  # la caja cambia con la pluma y el ángulo
FOUND_MIN = .62      # NCC a partir del cual el detalle «aparece»
DOUBT_MIN = .48      # entre DOUBT_MIN y FOUND_MIN: «parecido, revisar»
COLOR_MAX = 22.0     # ΔE máximo entre el color medio del detalle y el del lugar encontrado
CROP_SIDE = 480      # lado mayor del recorte con el que se busca


def upright_crop(c, run, entry, sha, box):
    """Recorte de la draga orientado como la máquina (gira 180° en cámaras invertidas)."""
    image = _load(c, entry, sha)
    x1, y1, x2, y2 = box["box"]
    crop = image.crop((math.floor(x1 * image.width), math.floor(y1 * image.height),
                       math.ceil(x2 * image.width), math.ceil(y2 * image.height)))
    if image_rotation(run, entry["id"]) == 180:
        crop = crop.rotate(180)
    return crop


def _array(crop, side=CROP_SIDE):
    import numpy as np
    from PIL import Image

    scale = side / max(crop.size)
    resized = crop.resize((max(8, round(crop.width * scale)), max(8, round(crop.height * scale))),
                          Image.Resampling.BILINEAR)
    return np.asarray(resized, dtype=np.float64) / 255


def _gray(rgb):
    return rgb @ [.299, .587, .114]


def _channels(rgb):
    """Luz y dos oponentes de color (rojo–verde, amarillo–azul), en escala 0–1."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    return [_gray(rgb), (r - g + 1) / 2, ((r + g) / 2 - b + 1) / 2]


def ncc_map(image, template):
    """NCC de ``template`` en todas las posiciones válidas de ``image`` (ambos en gris)."""
    import numpy as np

    th, tw = template.shape
    ih, iw = image.shape
    if th > ih or tw > iw or th < 4 or tw < 4:
        return None
    t = template - template.mean()
    t_norm = math.sqrt(float((t * t).sum()))
    if t_norm < 1e-6:
        return None
    shape = (ih + th - 1, iw + tw - 1)
    fft = np.fft.rfft2(image, shape) * np.conj(np.fft.rfft2(t, shape))
    corr = np.fft.irfft2(fft, shape)[:ih - th + 1, :iw - tw + 1]
    integral = np.pad(image, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    integral2 = np.pad(image * image, ((1, 0), (1, 0))).cumsum(0).cumsum(1)

    def window(s):
        return s[th:, tw:] - s[:-th, tw:] - s[th:, :-tw] + s[:-th, :-tw]

    n = th * tw
    local = window(integral2) - window(integral) ** 2 / n
    denom = np.sqrt(np.maximum(local, 1e-12)) * t_norm
    out = corr / denom
    out[local < 1e-6 * n] = 0  # zona lisa: no hay detalle que comparar
    return np.clip(out, -1, 1)


def find_detail(template_rgb, crop_rgb, relative_size):
    """Mejor lugar del detalle dentro del recorte de otra draga.

    ``relative_size`` es el tamaño del detalle como fracción del recorte original; el detalle se
    busca con ese mismo tamaño relativo (la máquina ocupa su caja) y con escalas vecinas.
    """
    import numpy as np
    from PIL import Image

    channels = _channels(crop_rgb)
    template_lab = _srgb_to_lab(template_rgb).reshape(-1, 3).mean(0)
    best = None
    for scale in SCALES:
        width = max(6, round(relative_size[0] * crop_rgb.shape[1] * scale))
        height = max(6, round(relative_size[1] * crop_rgb.shape[0] * scale))
        if width >= crop_rgb.shape[1] or height >= crop_rgb.shape[0]:
            continue
        resized = np.asarray(Image.fromarray((template_rgb * 255).astype("uint8")).resize(
            (width, height), Image.Resampling.BILINEAR), dtype=np.float64) / 255
        # NCC por canal (luz y dos ejes de color) promediado: un logo rojo y blanco no se confunde
        # con una raya negra del mismo dibujo. Canales sin textura en el detalle no votan.
        maps = [m for m in (ncc_map(a, b) for a, b in zip(channels, _channels(resized))) if m is not None]
        if not maps:
            continue
        scores = sum(maps) / len(maps)
        y, x = np.unravel_index(int(scores.argmax()), scores.shape)
        value = float(scores[y, x])
        if best is None or value > best["score"]:
            patch = crop_rgb[y:y + height, x:x + width]
            delta = float(np.linalg.norm(_srgb_to_lab(patch).reshape(-1, 3).mean(0) - template_lab))
            best = {"score": value, "color_delta": delta, "scale": scale,
                    "box": [x / crop_rgb.shape[1], y / crop_rgb.shape[0],
                            (x + width) / crop_rgb.shape[1], (y + height) / crop_rgb.shape[0]]}
    return best


def verdict(match):
    if not match or match["color_delta"] > COLOR_MAX:
        return "not_found"
    return "found" if match["score"] >= FOUND_MIN else "doubt" if match["score"] >= DOUBT_MIN else "not_found"


def search(c, image_id, detection_id, detail_box, note=""):
    """Busca el detalle marcado (caja 0–1 dentro del recorte orientado) en las demás dragas."""
    x1, y1, x2, y2 = detail_box
    if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1) or (x2 - x1) * (y2 - y1) < .0004:
        raise ValueError("Marca un detalle dentro del recorte de la draga.")
    run, observations = gallery(c, ("draga", "vagoneta"))
    by_detection = {(entry["id"], box["id"]): (entry, sha, box) for entry, sha, box in observations}
    if (image_id, detection_id) not in by_detection:
        return None
    entry, sha, box = by_detection[(image_id, detection_id)]
    query = _array(upright_crop(c, run, entry, sha, box))
    h, w = query.shape[:2]
    template = query[round(y1 * h):max(round(y2 * h), round(y1 * h) + 4), round(x1 * w):max(round(x2 * w), round(x1 * w) + 4)]
    matches = []
    for key, (other, other_sha, other_box) in by_detection.items():
        if other["id"] == image_id or other_sha == sha or other_box["class"] != box["class"]:
            continue
        crop = _array(upright_crop(c, run, other, other_sha, other_box))
        match = find_detail(template, crop, (x2 - x1, y2 - y1))
        if match is None:
            continue
        matches.append({"image_id": other["id"], "detection_id": other_box["id"], "path": other["path"],
                        "captured_date": other.get("captured_date"), "source_sha256": other_sha,
                        "score": round(match["score"], 4), "color_delta": round(match["color_delta"], 1),
                        "box": [round(v, 4) for v in match["box"]], "verdict": verdict(match)})
    order = {"found": 0, "doubt": 1, "not_found": 2}
    matches.sort(key=lambda m: (order[m["verdict"]], -m["score"], m["path"]))
    value = {"sample_id": run["sample_id"], "signature": run["signature"], "generated_at": now(),
             "query": {"image_id": image_id, "detection_id": detection_id, "source_sha256": sha,
                       "box": [round(v, 4) for v in detail_box], "note": note.strip()},
             "thresholds": {"found": FOUND_MIN, "doubt": DOUBT_MIN, "color_delta": COLOR_MAX},
             "matches": matches}
    write_json(c["out"] / "unit-details" / f"{image_id}-{detection_id}.json", value)
    return value


def confirm(c, image_id, detection_id, members, unit_id, evidence):
    """Guarda la confirmación de la persona como grupo «confirmed» en reid-review.json."""
    unit_id, evidence = unit_id.strip(), evidence.strip()
    if not unit_id or not evidence:
        raise ValueError("Para confirmar hace falta un identificador de unidad y la evidencia.")
    run, observations = gallery(c, ("draga", "vagoneta"))
    by_detection = {(entry["id"], box["id"]): sha for entry, sha, box in observations}
    classes = {(entry["id"], box["id"]): box["class"] for entry, _, box in observations}
    keys = [(image_id, detection_id)] + [(m["image_id"], m["detection_id"]) for m in members]
    missing = [f"{i}/{d}" for i, d in keys if (i, d) not in by_detection]
    if missing:
        raise ValueError("Estas dragas ya no están en la colección: " + ", ".join(missing))
    if len({classes[key] for key in keys}) != 1:
        raise ValueError("Solo se puede agrupar maquinaria de la misma clase.")
    review_path = c["out"] / "reid-review.json"
    review = read_json(review_path, {})
    context = (run["sample_id"], run["signature"])
    if (review.get("sample_id"), review.get("signature")) != context:
        if review.get("groups"):
            # Revisiones de otra corrida: se guardan aparte antes de empezar el archivo nuevo, para no perderlas.
            stamp = now().replace(":", "").replace("-", "")[:15]
            write_json(c["out"] / f"reid-review.anterior-{stamp}.json", review)
        review = {"sample_id": run["sample_id"], "signature": run["signature"], "groups": []}
    taken = {(m["image_id"], m["detection_id"]): g.get("unit_id") for g in review["groups"]
             if g.get("status") == "confirmed" and g.get("unit_id") != unit_id for m in g.get("members", [])}
    clash = [f"{i}/{d} ({taken[(i, d)]})" for i, d in keys if (i, d) in taken]
    if clash:
        raise ValueError("Estas dragas ya están confirmadas como otra unidad: " + ", ".join(clash)
                         + ". Quítalas de esa unidad antes de confirmarlas como " + unit_id + ".")
    group = next((g for g in review["groups"] if g.get("status") == "confirmed" and g.get("unit_id") == unit_id), None)
    if group and any(classes.get((member["image_id"], member["detection_id"]), classes[keys[0]]) != classes[keys[0]]
                     for member in group["members"]):
        raise ValueError("Ese identificador ya pertenece a otra clase de maquinaria.")
    if group is None:
        group = {"status": "confirmed", "unit_id": unit_id, "evidence": evidence, "members": []}
        review["groups"].append(group)
    elif evidence not in group["evidence"]:
        group["evidence"] = f"{group['evidence']} | {evidence}"
    present = {(m["image_id"], m["detection_id"]) for m in group["members"]}
    for key in keys:
        if key not in present:
            group["members"].append({"image_id": key[0], "detection_id": key[1], "source_sha256": by_detection[key]})
            present.add(key)
    group["confirmed_at"] = now()
    write_json(review_path, review)
    return {"unit_id": unit_id, "members": len(group["members"]), "evidence": group["evidence"]}
