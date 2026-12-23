"""Контур врезной мойки (type: sink в 30_builtin.yaml) — общая геометрия выреза в столешнице и чаши.

Без зависимостей (обычный Python и Blender). После правки формы — поднять BUILDER_VERSION в scripts/blender/build_3d.py.
Прямоугольник rect со скруглёнными углами; сзади (со стороны, противоположной front) — выступ внутрь под смеситель.
"""
import math


def outline(b, grow=0.0):
    """Точки контура [(x, y), …], мм. b — элемент YAML: rect, front, radius, notch {width, depth}. grow — отступ наружу."""
    x0, y0, x1, y1 = b["rect"]
    x0, y0, x1, y1 = x0 - grow, y0 - grow, x1 + grow, y1 + grow
    along_x = b["front"] in ("north", "south")
    a0, a1, n0, n1 = (x0, x1, y0, y1) if along_x else (y0, y1, x0, x1)     # a — вдоль фасада, n — в глубину
    if b["front"] in ("north", "east"): n0, n1 = n1, n0                    # n0 — передний край, n1 — задний
    s = 1 if n1 > n0 else -1
    pts = [(a0, n0), (a1, n0), (a1, n1)]
    nt = b.get("notch")
    if nt:
        c, w, d = (a0 + a1) / 2, nt["width"] / 2 - grow, nt["depth"]
        pts += [(c + w, n1), (c + w, n1 - s * d), (c - w, n1 - s * d), (c - w, n1)]
    pts.append((a0, n1))
    r = b.get("radius", 40) + grow
    out = []
    for i, p in enumerate(pts):                                             # скругление каждого угла дугой
        q, t = pts[i - 1], pts[(i + 1) % len(pts)]
        u = [(q[k] - p[k]) for k in (0, 1)]; v = [(t[k] - p[k]) for k in (0, 1)]
        lu, lv = math.hypot(*u), math.hypot(*v)
        rr = min(r, lu / 2.01, lv / 2.01)
        u = [k / lu for k in u]; v = [k / lv for k in v]                    # углы прямые → центр p + (u + v)·r
        for j in range(9):
            g = math.pi / 2 * j / 8
            out.append(tuple(p[k] + rr * (u[k] * (1 - math.sin(g)) + v[k] * (1 - math.cos(g))) for k in (0, 1)))
    return out if along_x else [(n, a) for a, n in out]
