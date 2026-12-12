"""Условный кроссовок для деталей мебели (поле детали sneaker) — общая геометрия для сборки 3D и проверок.

Без зависимостей (обычный Python и Blender). После правки формы — поднять BUILDER_VERSION в scripts/blender/build_3d.py
(иначе слой мебели не пересоберётся: YAML не менялся). Кроссовок строится лофтом: сечения поперёк подошвы, от носка к пятке.
Локальные координаты: s — вдоль плоскости подошвы от носка (0…length), w — поперёк (по x), h — от плоскости
подошвы вверх (к верху кроссовка). Плоскость подошвы проходит через точку toe [y, z] под углом angle° к горизонтали,
пятка уходит в сторону heel (s — к югу, −y; n — к северу, +y), верх кроссовка смотрит в другую сторону.

sneaker: {toe: [y, z], heel: n|s, angle, length, width, height, side: l|r, part: sole|upper|lining}
  side — левый / правый: внутренняя сторона (большой палец, выемка свода) у левого к +x, у правого к −x
  part — подошва (белая), верх, тёмная подкладка в проёме для ноги (тонкая корка по верху верха)
Ширина width — по подошве в самом широком месте; height — верх пятки над плоскостью подошвы.
"""
import math

# доля половины ширины по длине (t = s / length): снаружи и с внутренней стороны (там выемка свода)
_LAT = [(0, .10), (.02, .40), (.05, .58), (.10, .74), (.20, .88), (.30, .96), (.40, .97), (.55, .92), (.70, .88),
        (.85, .86), (.94, .74), (.98, .48), (1, .12)]
_MED = [(0, .10), (.02, .50), (.05, .72), (.10, .86), (.20, .98), (.30, 1.02), (.40, .98), (.55, .80), (.65, .76),
        (.78, .80), (.88, .80), (.94, .70), (.98, .46), (1, .12)]
# верх по середине, доля height: носок, подъём, язычок, вырез у щиколотки, задник
_TOP = [(0, .20), (.03, .28), (.08, .37), (.18, .45), (.30, .52), (.42, .60), (.55, .72), (.64, .80), (.67, .75),
        (.72, .67), (.80, .68), (.88, .80), (.95, 1.0), (.985, .96), (1, .83)]
_N_LEN, _N_ARC, _P = 26, 12, 3.0          # сечений по длине, точек на дуге сечения, «квадратность» сечения
_OPEN = (.68, .93)                         # проём для ноги по длине (t)


def _lerp(tab, t):
    for (t0, v0), (t1, v1) in zip(tab, tab[1:]):
        if t <= t1:
            return v0 + (v1 - v0) * (t - t0) / (t1 - t0)
    return tab[-1][1]


def _sole_bottom(t):                       # подъём носка и скос пятки над плоскостью подошвы, доля height
    if t < .12: return .11 * (1 - t / .12) ** 2
    if t > .90: return .20 * ((t - .90) / .10) ** 1.6
    return 0.0


def _arc(wl, wr, h0, h1, n=_N_ARC, p=_P):
    """Свод сечения от (wr, h0) через верх h1 к (wl, h0); wl < 0 < wr."""
    pts = []
    for k in range(n + 1):
        th = math.pi * k / n
        c, s_ = math.cos(th), math.sin(th)
        w = (wr if c >= 0 else -wl) * math.copysign(abs(c) ** (2 / p), c)
        pts.append((w, h0 + (h1 - h0) * abs(s_) ** (2 / p)))
    return pts


def _dome(w, wl, wr, h0, h1, p=_P):
    """Высота свода _arc над точкой w (wl < 0 < wr)."""
    c = min(1.0, abs(w) / (wr if w >= 0 else -wl)) ** (p / 2)
    return h0 + (h1 - h0) * math.sqrt(max(0.0, 1 - c * c)) ** (2 / p)


def _rings_local(sh):
    L, W, H = sh["length"], sh["width"], sh["height"]
    m = 1 if sh.get("side", "r") == "l" else -1          # внутренняя сторона: левый → +w
    half = W / 2 / 1.02
    part = sh.get("part", "upper")
    rings = []
    ts = [k / _N_LEN for k in range(_N_LEN + 1)]
    if part == "lining":
        a, b = _OPEN
        ts = [a + (b - a) * k / 10 for k in range(11)]
    for t in ts:
        s = L * t
        wc = m * half * .10 * max(0.0, 1 - t / .3)           # носок смещён к большому пальцу
        bl, bm = _lerp(_LAT, t) * half, _lerp(_MED, t) * half
        wpos, wneg = (bm, bl) if m > 0 else (bl, bm)          # к +w и к −w
        hb = _sole_bottom(t) * H
        st = (.18 + .07 * t) * H                              # верх подошвы
        if part == "sole":
            ring = [(wc + w, s, h) for w, h in _arc(-wneg, wpos, (hb + st) / 2, st, n=_N_ARC // 2, p=6)]
            ring += [(wc + w, s, h) for w, h in _arc(-wneg, wpos, (hb + st) / 2, hb, n=_N_ARC // 2, p=6)][::-1][1:-1]
            # нижняя половина — тот же свод, перевёрнутый вниз (вершина — низ подошвы)
        else:
            k = .96                                           # верх чуть уже подошвы
            top = _lerp(_TOP, t) * H
            if part == "upper":
                ring = [(wc + w, s, h) for w, h in _arc(-wneg * k, wpos * k, st - 1, top)]
            else:                                             # подкладка: эллипс по верху верха в проёме
                a, b = _OPEN
                e = math.sqrt(max(0.0, 1 - ((2 * t - a - b) / (b - a)) ** 2))
                lim = max(.02, .62 * e)
                ws = [lim * (-wneg + (wneg + wpos) * j / 7) * k for j in range(8)]
                cap = [(w, _dome(w, -wneg * k, wpos * k, st - 1, top)) for w in ws]
                ring = [(wc + w, s, h + .8) for w, h in cap] + [(wc + w, s, h + .3) for w, h in cap[::-1]]
        rings.append(ring)
    return rings


def to_world(sh, xc, w, s, h):
    a = math.radians(sh["angle"]); ty, tz = sh["toe"]
    sg = -1 if sh["heel"] == "s" else 1
    return (xc + w, ty + sg * (s * math.cos(a) - h * math.sin(a)), tz + s * math.sin(a) + h * math.cos(a))


def rings(sh, xc):
    """Сечения в мировых мм (x, y, z), от носка к пятке; все одной длины."""
    return [[to_world(sh, xc, *p) for p in r] for r in _rings_local(sh)]


def bounds(sh, xc):
    """Габарит (x0, y0, x1, y1, z0, z1), мм."""
    pts = [p for r in rings(sh, xc) for p in r]
    xs, ys, zs = zip(*pts)
    return min(xs), min(ys), max(xs), max(ys), min(zs), max(zs)
