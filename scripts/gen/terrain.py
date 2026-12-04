"""Рельеф вокруг дома (слой 60_site.yaml → site.terrain): плитки высот terrarium → кольца сетки в метрах.

Плитки: AWS Terrain Tiles (https://registry.opendata.aws/terrain-tiles/), формат terrarium:
    высота, м = R * 256 + G + B / 256 − 32768;  проекция Web Mercator, 256 × 256.
Скачиваются отдельно (scripts/fetch_terrain.py) в data/site/terrarium/{z}/{x}/{y}.png — сборка в сеть не ходит.

Кольца (rings): квадратные сетки вокруг дома, x — на восток, y — на север (м).
Внутреннее кольцо — частое, следующее — реже и с «дыркой» под внутреннее. Края внутреннего кольца
подгоняются под сетку внешнего (линейно вдоль края), чтобы на стыке не было щелей.
"""
import math, pathlib
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[2]
TILES = ROOT / "data" / "site" / "terrarium"
URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
EARTH_R = 6371000.0
REFRACTION_K = 0.13            # атмосферная рефракция: видимая кривизна ≈ (1 − k)


def m_per_deg(lat):
    p = math.radians(lat)
    return (111132.92 - 559.82 * math.cos(2 * p) + 1.175 * math.cos(4 * p),   # широта
            111412.84 * math.cos(p) - 93.5 * math.cos(3 * p))                  # долгота


def to_latlon(lat0, lon0, east, north):
    mlat, mlon = m_per_deg(lat0)
    return lat0 + np.asarray(north) / mlat, lon0 + np.asarray(east) / mlon


def global_px(lat, lon, z):
    """Пиксель Web Mercator на уровне z (плитки 256)."""
    n = 256 * 2 ** z
    lat = np.radians(np.asarray(lat, dtype=float))
    return (np.asarray(lon, dtype=float) + 180) / 360 * n, (1 - np.arcsinh(np.tan(lat)) / math.pi) / 2 * n


def ring_tiles(lat0, lon0, ring):
    """Плитки (z, x, y), покрывающие кольцо (с запасом в 1 пиксель)."""
    h, z = ring["half"], ring["zoom"]
    la, lo = to_latlon(lat0, lon0, np.array([-h, h]), np.array([-h, h]))
    px, py = global_px(la, lo, z)
    x0, x1 = int((px.min() - 2) // 256), int((px.max() + 2) // 256)
    y0, y1 = int((py.min() - 2) // 256), int((py.max() + 2) // 256)
    return [(z, x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]


def _decode(path):
    from PIL import Image
    a = np.asarray(Image.open(path).convert("RGB"), dtype=np.float64)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


def sample(lat, lon, z, tiles):
    """Высоты (м) в точках lat/lon — билинейно по мозаике плиток уровня z."""
    xs = sorted({t[1] for t in tiles}); ys = sorted({t[2] for t in tiles})
    mosaic = np.zeros((len(ys) * 256, len(xs) * 256))
    for (tz, tx, ty) in tiles:
        p = TILES / str(tz) / str(tx) / f"{ty}.png"
        if not p.exists():
            raise FileNotFoundError(f"нет плитки высот {p.relative_to(ROOT)} — запустите scripts/fetch_terrain.py")
        j, i = ys.index(ty), xs.index(tx)
        mosaic[j * 256:(j + 1) * 256, i * 256:(i + 1) * 256] = _decode(p)
    px, py = global_px(lat, lon, z)
    fx, fy = px - xs[0] * 256 - 0.5, py - ys[0] * 256 - 0.5          # центр пикселя
    x0 = np.clip(np.floor(fx).astype(int), 0, mosaic.shape[1] - 2); tx = np.clip(fx - x0, 0, 1)
    y0 = np.clip(np.floor(fy).astype(int), 0, mosaic.shape[0] - 2); ty = np.clip(fy - y0, 0, 1)
    a, b = mosaic[y0, x0], mosaic[y0, x0 + 1]
    c, d = mosaic[y0 + 1, x0], mosaic[y0 + 1, x0 + 1]
    return (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty


def check_rings(rings):
    for k, r in enumerate(rings):
        if r["half"] % r["step"]:
            raise ValueError(f"terrain.rings[{k}]: half {r['half']} не делится на step {r['step']}")
        if k + 1 < len(rings) and r["half"] % rings[k + 1]["step"]:
            raise ValueError(f"terrain.rings[{k}]: half {r['half']} не делится на step следующего кольца {rings[k + 1]['step']}")


def build_rings(lat0, lon0, cfg):
    """→ (h0, [высоты n×n, м]): строка — север (строка 0 = юг), столбец — восток (0 = запад)."""
    rings = cfg["rings"]; check_rings(rings)
    sea = cfg.get("sea_level", 0)
    out = []
    for r in rings:
        n = 2 * r["half"] // r["step"] + 1
        v = np.linspace(-r["half"], r["half"], n)
        E, N = np.meshgrid(v, v)                                     # [строка = север, столбец = восток]
        la, lo = to_latlon(lat0, lon0, E, N)
        h = sample(la, lo, r["zoom"], ring_tiles(lat0, lon0, r))
        h = np.where(h < sea + 0.5, sea - 1.0, h)                    # море — ровная гладь чуть ниже уровня
        if cfg.get("curvature", True):
            h = h - (1 - REFRACTION_K) * (E ** 2 + N ** 2) / (2 * EARTH_R)
        out.append(h)
    # стыки: край внутреннего кольца — по сетке внешнего (линейно вдоль края)
    for k in range(len(rings) - 2, -1, -1):
        r, R, H = rings[k], rings[k + 1], out[k + 1]
        n = out[k].shape[0]
        v = np.linspace(-r["half"], r["half"], n)
        g = lambda c: (c + R["half"]) / R["step"]                    # координата → индекс во внешней сетке
        def outer(e, nn):
            fe, fn = g(e), g(nn)
            i0, j0 = np.clip(np.floor(fe).astype(int), 0, H.shape[1] - 2), np.clip(np.floor(fn).astype(int), 0, H.shape[0] - 2)
            te, tn = fe - i0, fn - j0
            return (H[j0, i0] * (1 - te) + H[j0, i0 + 1] * te) * (1 - tn) + (H[j0 + 1, i0] * (1 - te) + H[j0 + 1, i0 + 1] * te) * tn
        hk = out[k]
        hk[0, :] = outer(v, np.full(n, v[0])); hk[-1, :] = outer(v, np.full(n, v[-1]))
        hk[:, 0] = outer(np.full(n, v[0]), v); hk[:, -1] = outer(np.full(n, v[-1]), v)
    # высота земли у дома — по самому частому кольцу (центр сетки)
    c = out[0].shape[0] // 2
    h0 = float(out[0][c, c])
    return h0, out
