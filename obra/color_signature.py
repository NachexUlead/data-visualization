"""Firma de color de una draga: qué colores tiene la máquina y en qué proporción.

Sirve para decir si dos detecciones *pueden* ser la misma unidad (amarilla con orugas negras
frente a negra con cabina amarilla). No confirma identidad: dos máquinas del mismo modelo y
pintura tienen la misma firma. La confirmación sigue necesitando evidencia de la unidad.

Pasos, todos explicables:
1. Balance de blancos por foto (mundo gris con los píxeles no saturados fuera de la caja), para
   que la luz de la mañana, la tarde o una cámara distinta no cambie el color.
2. Recorte de la caja con un anillo de contexto. Los colores que abundan en el anillo (tierra,
   cielo, vegetación) pesan menos dentro de la caja, y el centro pesa más que el borde.
3. Espacio Lab: el tono (a, b) importa más que la luminosidad, que cambia con sombra y nubes.
4. Firma: histograma de tonos cromáticos + grises por luminosidad, por toda la máquina y por
   zonas (parte alta: cabina, pluma y contrapeso; parte baja: orugas), y una paleta de colores
   dominantes con nombre para mostrarla en el visor.
"""

import math

METHOD = "color-lab-v1"
HUE_BINS = 12
CHROMA_SPLIT = 30.0     # croma que separa colores apagados de vivos
CHROMATIC_MIN = 12.0    # por debajo, el píxel cuenta como gris/negro/blanco
GRAY_BINS = (32.0, 62.0)  # negro | gris | blanco, en L*
UPPER_FRACTION = .62    # parte alta de la caja (superestructura); el resto son las orugas
MAX_SIDE = 160
WB_STRENGTH = 1.0   # 1,0 = mundo gris completo (ganancias limitadas a 0,6–1,6); <1 lo haría parcial si el suelo café engaña
FG_FLOOR = .15
DARK_L = 0.0      # apagado (0): subirlo haría que la sombra profunda cuente como negro en vez de color
PALETTE_SIZE = 4
# Umbrales del veredicto. «Coinciden» se recalibró (2-dic-2026) con 29 500 pares etiquetados a
# mano de proeri: con 0,75 el 24–31 % de los pares de máquinas DISTINTAS salían «coinciden»; con
# 0,85 bajan al ~2 %. «Distintos» (< 0,55) no cambió: es el veto del seguimiento foto a foto y
# solo bloquea el 1 % de los pasos de la misma máquina. Ver docs/misma-unidad.md.
SAME_MIN = .85
CLOSE_MIN = .55

_BINS = HUE_BINS * 2 + len(GRAY_BINS) + 1


def _srgb_to_lab(rgb):
    import numpy as np

    linear = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
    m = np.asarray([[.4124564, .3575761, .1804375], [.2126729, .7151522, .0721750], [.0193339, .1191920, .9503041]])
    xyz = linear @ m.T / np.asarray([.95047, 1.0, 1.08883])
    f = np.where(xyz > (6 / 29) ** 3, np.cbrt(xyz), xyz / (3 * (6 / 29) ** 2) + 4 / 29)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], axis=-1)


def _lab_to_hex(lab):
    import numpy as np

    L, a, b = lab
    fy = (L + 16) / 116
    f = np.asarray([fy + a / 500, fy, fy - b / 200])
    xyz = np.where(f > 6 / 29, f ** 3, 3 * (6 / 29) ** 2 * (f - 4 / 29)) * np.asarray([.95047, 1.0, 1.08883])
    m = np.asarray([[3.2404542, -1.5371385, -.4985314], [-.9692660, 1.8760108, .0415560], [.0556434, -.2040259, 1.0572252]])
    linear = np.clip(m @ xyz, 0, 1)
    rgb = np.where(linear <= .0031308, 12.92 * linear, 1.055 * linear ** (1 / 2.4) - .055)
    return "#" + "".join(f"{int(round(v * 255)):02x}" for v in np.clip(rgb, 0, 1))


def color_name(lab):
    """Nombre corto en español para un color Lab (para leer la paleta, no para decidir)."""
    L, a, b = (float(v) for v in lab)
    chroma = math.hypot(a, b)
    if chroma < 22 or (L < 35 and chroma < 25):  # un negro azulado sigue siendo negro
        return "negro" if L < GRAY_BINS[0] + 6 else "blanco" if L > 78 else "gris"
    hue = math.degrees(math.atan2(b, a)) % 360
    if hue < 25 or hue >= 345:
        return "rojo"
    if hue < 60:
        return "naranja" if L >= 50 else "café"
    if hue < 100:
        return "amarillo" if L >= 45 else "ocre"
    if hue < 170:
        return "verde"
    if chroma < 35 and hue >= 200:
        return "gris azulado"  # sombras y cielo reflejado: no es pintura azul ni morada
    if hue < 285:
        return "azul"
    return "morado"


def _bins(lab):
    """Cada píxel reparte su peso entre los dos tonos vecinos, sin saltos en el borde de un bin."""
    import numpy as np

    L, a, b = lab[:, 0], lab[:, 1], lab[:, 2]
    chroma = np.hypot(a, b)
    position = (np.degrees(np.arctan2(b, a)) % 360) / (360 / HUE_BINS) - .5
    low = np.floor(position)
    frac = position - low
    offset = HUE_BINS * (chroma >= CHROMA_SPLIT)
    first = (low.astype(int) % HUE_BINS) + offset
    second = ((low.astype(int) + 1) % HUE_BINS) + offset
    gray = HUE_BINS * 2 + np.digitize(L, GRAY_BINS)
    chromatic = (chroma >= CHROMATIC_MIN) & (L >= DARK_L)
    return (np.where(chromatic, first, gray).astype(int), np.where(chromatic, second, gray).astype(int),
            np.where(chromatic, 1 - frac, 1.0))


def _raw_histogram(bins, weights):
    import numpy as np

    first, second, share = bins
    return (np.bincount(first, weights=weights * share, minlength=_BINS)
            + np.bincount(second, weights=weights * (1 - share), minlength=_BINS))


def _histogram(bins, weights):
    total = float(weights.sum())
    if total <= 0:
        return [0.0] * _BINS
    return (_raw_histogram(bins, weights) / total).round(5).tolist()


def _palette(lab, weights, size=PALETTE_SIZE):
    """K-medias ponderado y determinista sobre (L/2, a, b): la luz cuenta la mitad que el tono."""
    import numpy as np

    keep = weights > 0
    points, w = lab[keep], weights[keep]
    if len(points) == 0:
        return []
    scaled = points * np.asarray([.5, 1, 1])
    order = np.argsort(scaled[:, 0] + .01 * np.hypot(scaled[:, 1], scaled[:, 2]))
    cumulative = np.cumsum(w[order]) / w.sum()
    centers = np.stack([scaled[order[np.searchsorted(cumulative, (i + .5) / size)]] for i in range(size)])
    for _ in range(12):
        nearest = ((scaled[:, None, :] - centers[None]) ** 2).sum(-1).argmin(1)
        for k in range(size):
            mask = nearest == k
            if w[mask].sum() > 0:
                centers[k] = (scaled[mask] * w[mask, None]).sum(0) / w[mask].sum()
    nearest = ((scaled[:, None, :] - centers[None]) ** 2).sum(-1).argmin(1)
    out = []
    for k in range(size):
        share = float(w[nearest == k].sum() / w.sum())
        if share < .03:
            continue
        lab_center = centers[k] / np.asarray([.5, 1, 1])
        out.append({"lab": [round(float(v), 1) for v in lab_center], "hex": _lab_to_hex(lab_center),
                    "name": color_name(lab_center), "share": round(share, 3)})
    return sorted(out, key=lambda p: -p["share"])


def describe(image, box, rotation=0):
    """Firma de color de la caja ``box`` (x1, y1, x2, y2 normalizados) en una imagen PIL."""
    import numpy as np
    from PIL import Image

    rgb_image = image.convert("RGB")
    W, H = rgb_image.size
    x1, y1, x2, y2 = box
    bw, bh = max(x2 - x1, 1 / W), max(y2 - y1, 1 / H)
    margin = .18
    region = (max(0.0, x1 - margin * bw), max(0.0, y1 - margin * bh), min(1.0, x2 + margin * bw), min(1.0, y2 + margin * bh))
    left, top = math.floor(region[0] * W), math.floor(region[1] * H)
    right, bottom = max(math.ceil(region[2] * W), left + 2), max(math.ceil(region[3] * H), top + 2)
    crop = rgb_image.crop((left, top, right, bottom))
    scale = min(1.0, MAX_SIDE / max(crop.size))
    size = (max(2, round(crop.width * scale)), max(2, round(crop.height * scale)))
    pixels = np.asarray(crop.resize(size, Image.Resampling.BILINEAR), dtype=np.float64) / 255
    if rotation == 180:
        pixels = pixels[::-1, ::-1]  # misma convención que el buscador DINOv2: la máquina derecha

    # 1. Balance de blancos con el resto de la foto (mundo gris robusto: sin saturados ni negros).
    small = np.asarray(rgb_image.resize((min(W, 256), min(H, 256)), Image.Resampling.BILINEAR), dtype=np.float64) / 255
    sy, sx = np.mgrid[0:small.shape[0], 0:small.shape[1]]
    u, v = (sx + .5) / small.shape[1], (sy + .5) / small.shape[0]
    outside = ~((u >= x1) & (u <= x2) & (v >= y1) & (v <= y2))
    lum = small.mean(-1)
    usable = outside & (lum > .08) & (small.max(-1) < .97)
    reference = small[usable] if usable.sum() > 200 else small.reshape(-1, 3)
    means = np.clip(reference.mean(0), .02, None)
    gains = np.clip(means.mean() / means, .6, 1.6) ** WB_STRENGTH
    # Exposición: la mediana de luminosidad de la escena se lleva a 0,45 (con límites suaves).
    exposure = float(np.clip(.45 / max(np.median(reference.mean(-1)), .02), .6, 1.8))
    balanced = np.clip(pixels * gains * exposure, 0, 1)
    lab = _srgb_to_lab(balanced)

    # 2. Pesos: dentro de la caja, centro > borde, y menos peso a los colores del anillo de fondo.
    h, w = lab.shape[:2]
    gy, gx = np.mgrid[0:h, 0:w]
    px = region[0] + (gx + .5) / w * (region[2] - region[0])
    py = region[1] + (gy + .5) / h * (region[3] - region[1])
    if rotation == 180:
        px, py = region[0] + region[2] - px, region[1] + region[3] - py
    inside = (px >= x1) & (px <= x2) & (py >= y1) & (py <= y2)
    cx, cy = (px - (x1 + x2) / 2) / (bw / 2), (py - (y1 + y2) / 2) / (bh / 2)
    center = np.clip(1.15 - .6 * (cx ** 2 + cy ** 2), .25, 1.0)
    flat = lab.reshape(-1, 3)
    bins = _bins(flat)
    ring = (~inside).ravel().astype(float)
    box_mask = inside.ravel().astype(float)
    if ring.sum() >= 20 and box_mask.sum() >= 20:
        ring_hist = _raw_histogram(bins, ring) / ring.sum()
        box_hist = _raw_histogram(bins, box_mask) / box_mask.sum()
        # Probabilidad de que el color sea de la máquina: cuánto más abunda en la caja que en el anillo.
        machine = np.clip((box_hist - ring_hist) / np.maximum(box_hist, 1e-6), 0, 1)
        first, second, share = bins
        foreground = (FG_FLOOR + (1 - FG_FLOOR) * (share * machine[first] + (1 - share) * machine[second])).reshape(h, w)
    else:
        foreground = np.ones((h, w))
    weights = np.where(inside, center * foreground, 0.0)
    if weights.sum() <= 0:
        weights = inside.astype(float)

    height = (py - y1) / bh
    if rotation == 180:
        height = 1 - height  # con la cámara invertida, la cabina queda abajo en la foto original
    upper = inside & (height <= UPPER_FRACTION)
    lower = inside & ~upper
    flat_w = weights.ravel()
    return {
        "method": METHOD,
        "histogram": _histogram(bins, flat_w),
        "zones": {"alta": _histogram(bins, flat_w * upper.ravel()),
                  "baja": _histogram(bins, flat_w * lower.ravel())},
        "palette": _palette(flat, flat_w),
        "white_balance": [round(float(g), 3) for g in gains],
        "foreground_share": round(float((foreground * inside).sum() / max(inside.sum(), 1)), 3),
    }


def _bhattacharyya(p, q):
    if not any(p) or not any(q):
        return None
    return min(1.0, math.fsum(math.sqrt(a * b) for a, b in zip(p, q, strict=True)))


def _palette_similarity(a, b):
    """Cuánto color hay que «mover» para pasar de una paleta a la otra (distancia de transporte).

    Respeta las proporciones: 80 % negro con 10 % amarillo no se parece a 75 % amarillo con 20 % negro
    aunque los dos tengan negro y amarillo. El tono pesa más que la luz y el croma, que cambian con la sombra.
    """
    if not a or not b:
        return None

    def delta(p, q):
        # En LCh: el tono pesa completo; croma y luz pesan menos porque cambian con la exposición.
        c1, c2 = math.hypot(p[1], p[2]), math.hypot(q[1], q[2])
        dh = math.atan2(p[2], p[1]) - math.atan2(q[2], q[1])
        hue = 2 * math.sqrt(c1 * c2) * math.sin(dh / 2)
        return math.sqrt(((p[0] - q[0]) * .35) ** 2 + ((c1 - c2) * .5) ** 2 + hue ** 2)

    left = [c["share"] / math.fsum(x["share"] for x in a) for c in a]
    right = [c["share"] / math.fsum(x["share"] for x in b) for c in b]
    pairs = sorted((delta(p["lab"], q["lab"]), i, j) for i, p in enumerate(a) for j, q in enumerate(b))
    cost = 0.0
    for d, i, j in pairs:  # transporte voraz: con paletas de ≤4 colores es casi el óptimo
        moved = min(left[i], right[j])
        if moved > 0:
            cost += moved * d
            left[i] -= moved
            right[j] -= moved
    return math.exp(-cost / 20)


def similarity(a, b):
    """Parecido de color entre dos firmas, de 0 a 1, con el detalle de cada parte."""
    if not a or not b or a.get("method") != METHOD or b.get("method") != METHOD:
        return None
    whole = _bhattacharyya(a["histogram"], b["histogram"])
    if whole is None:
        return None
    zones = [s for s in (_bhattacharyya(a["zones"][z], b["zones"][z]) for z in ("alta", "baja")) if s is not None]
    zone = sum(zones) / len(zones) if zones else whole
    palette = _palette_similarity(a.get("palette"), b.get("palette"))
    palette = whole if palette is None else palette
    score = .45 * whole + .25 * zone + .30 * palette
    return {"method": METHOD, "score": round(score, 4), "histogram": round(whole, 4), "zones": round(zone, 4),
            "palette": round(palette, 4), "verdict": verdict(score)}


def verdict(score):
    if score is None:
        return None
    return "same" if score >= SAME_MIN else "close" if score >= CLOSE_MIN else "different"


def summary(signature):
    """Lo que el visor muestra: paleta con nombres y porcentajes (los tonos con el mismo nombre se suman)."""
    if not signature:
        return None
    merged = {}
    for p in signature.get("palette", []):
        item = merged.setdefault(p["name"], {"name": p["name"], "hex": p["hex"], "share": 0.0})
        item["share"] = round(item["share"] + p["share"], 3)
    return sorted(merged.values(), key=lambda p: -p["share"])
