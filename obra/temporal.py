"""Photographic differences in the common field of view of two dated captures."""
from base64 import b64encode
from io import BytesIO

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from .periods import camera_key
from .sources import open_source


def view_key(entry, result):
    view = result.get("view_id") or entry.get("view_id")
    return ("vista", view) if view else ("cámara", entry.get("camera_id") or camera_key(entry))


def _encode(image):
    buffer = BytesIO()
    image.save(buffer, "JPEG", quality=88)
    return "data:image/jpeg;base64," + b64encode(buffer.getvalue()).decode("ascii")


def _read(c, entry, rotation):
    with open_source(c, entry) as (source, _), Image.open(source) as raw:
        image = ImageOps.exif_transpose(raw).convert("RGB")
    if rotation:
        image = image.rotate(180)
    image.thumbnail((640, 640))
    return image


def _gray(image, blur):
    return np.asarray(image.convert("L").filter(ImageFilter.GaussianBlur(blur)), dtype=np.float32)


def _edges(image):
    gy, gx = np.gradient(_gray(image, 1))
    return np.clip(np.hypot(gx, gy), 0, 35)


def _overlap(size, dx, dy):
    w, h = size
    a = (max(0, -dx), max(0, -dy), min(w, w - dx), min(h, h - dy))
    return a, (a[0] + dx, a[1] + dy, a[2] + dx, a[3] + dy)


def _patch(array, box):
    left, top, right, bottom = box
    return array[top:bottom, left:right]


def _alignment(before, after):
    a, b = _edges(before), _edges(after)
    h, w = a.shape
    window = np.outer(np.hanning(h), np.hanning(w))
    left = np.fft.rfft2((a - a.mean()) * window)
    right = np.fft.rfft2((b - b.mean()) * window)
    cross = right * left.conj()
    phase = np.fft.fftshift(np.fft.irfft2(cross / np.maximum(np.abs(cross), 1e-9), s=a.shape))
    xs, ys = int(w * .12), int(h * .12)
    region = phase[h // 2 - ys:h // 2 + ys + 1, w // 2 - xs:w // 2 + xs + 1]
    y, x = np.unravel_index(np.argmax(region), region.shape)
    scores = []
    for dx, dy in ((0, 0), (int(x) - xs, int(y) - ys)):
        p, q = _overlap(before.size, dx, dy)
        aa, bb = _patch(a, p).ravel(), _patch(b, q).ravel()
        aa, bb = aa - aa.mean(), bb - bb.mean()
        denominator = float(np.linalg.norm(aa) * np.linalg.norm(bb))
        score = float(np.dot(aa, bb)) / denominator if denominator else 0
        scores.append((score, dx, dy))
    return scores[1] if scores[1][0] > scores[0][0] + .025 else scores[0]


def compare(c, before, after, rotation):
    first, second = (_read(c, entry, rotation) for entry in (before, after))
    if min(*first.size, *second.size) < 32 or abs((first.width / first.height) / (second.width / second.height) - 1) > .025:
        return {"status": "unreliable", "reason": "Las proporciones o la resolución de las fotos impiden alinearlas."}
    second = second.resize(first.size, Image.Resampling.LANCZOS)
    corr, dx, dy = _alignment(first, second)
    if corr < .40:
        return {"status": "unreliable", "reason": "Los bordes de las capturas no coinciden lo suficiente para medir cambios.",
                "alignment": round(corr, 3)}
    a_box, b_box = _overlap(first.size, dx, dy)
    a, b = first.crop(a_box), second.crop(b_box)
    left, right = _gray(a, 1.5), _gray(b, 1.5)
    l10, l90 = np.percentile(left, [10, 90])
    r10, r90 = np.percentile(right, [10, 90])
    if min(l90 - l10, r90 - r10) < 20:
        return {"status": "unreliable", "reason": "Una captura tiene muy poco contraste para medir cambios."}
    scale = float(np.clip((l90 - l10) / (r90 - r10), .65, 1.55))
    corrected = np.clip((right - r10) * scale + l10, 0, 255)
    mask = Image.fromarray((np.abs(left - corrected) >= 28).astype(np.uint8) * 255)
    mask = mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
    marked = Image.composite(Image.blend(b, Image.new("RGB", b.size, "#ffad00"), .62), b, mask)
    return {"status": "aligned", "alignment": round(corr, 3), "shift": [dx, dy],
            "overlap_percent": round(100 * a.width * a.height / (first.width * first.height), 1),
            "changed_percent": round(float(np.count_nonzero(np.asarray(mask))) / (a.width * a.height) * 100, 1),
            "before": _encode(a), "after": _encode(b), "map": _encode(marked)}
