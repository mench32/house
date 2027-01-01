"""dims.json — размеры стен и проёмов для просмотрщика (галочка «Размеры»).

Комнаты → грани стен по контуру комнаты (внутренние, как меряют рулеткой): длина, высота, проёмы на грани.
Всё в мм, координаты плана; s0/s1 — отступ от начала грани a. Комната — слева от направления a → b.
exact: true — размер измерен или задан со слов; false — с плана, с фото или допущение (в просмотрщике «≈»).
Расстояния точны, только если пара (стены, проёмы, предметы) есть в measured_spans (10_shell.yaml).
items — мебель, техника, встроенное: какие размеры точны и как считать (sizes в 00_project.yaml).
"""
import json, math
from shapely.geometry import LineString, Polygon
from shapely.geometry.polygon import orient

KNOWN = ("measured", "user")
GUESS = ("assumed", "photo", "plan", "plan_estimate", "generated", None)   # остальное (ikea, bosch, user…) — точные данные


def _items(m):
    """Предметы: что в их размерах точно. width/depth/height — сам предмет, floor — высота от пола.
    Габариты и места просмотрщик берёт из 3D: они зависят от вариантов."""
    cfg = m.project.get("sizes") or {}
    out = {}
    for f in [*m.builtin, *m.furniture, *m.appliances]:
        src, miss = f.get("src"), set(f.get("assumed") or [])
        if isinstance(src, dict):
            size, h = src.get("size") not in GUESS, src.get("height")
            dim = lambda k: src[k] not in GUESS if k in src else size
            if size and "height" in src: src = {k: v for k, v in src.items() if k != "height"}   # height у предмета с размером — на какой высоте висит
            floor = h not in GUESS if h else src.get("position") not in GUESS
        else:
            size = floor = src not in GUESS
            dim = lambda k: size and k not in miss
        it = {"width_exact": dim("width"), "depth_exact": dim("depth"), "height_exact": dim("height"), "floor_exact": floor}
        for k in (cfg.get("guess") or {}).get(f["id"], []): it[f"{k}_exact"] = False
        if f.get("front"): it["front"] = f["front"]
        if f["id"] in (cfg.get("body") or {}): it["body"] = cfg["body"][f["id"]]
        for k in ("separate", "passive", "with_handle"):
            if f["id"] in (cfg.get(k) or []): it[k] = True
        out[f["id"]] = it
    for a, b in (cfg.get("same_as") or {}).items():
        out[a] = {"same_as": b}
    return out


def _corners(poly):
    """Вершины контура против часовой стрелки, без лишних точек на прямых."""
    pts = list(orient(poly, 1.0).exterior.coords)[:-1]
    def turn(i):
        (ax, ay), (bx, by), (cx, cy) = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
        return abs((bx - ax) * (cy - by) - (by - ay) * (cx - bx)) > 1e-3 * math.dist(pts[i - 1], pts[i]) * math.dist(pts[i], pts[(i + 1) % len(pts)])
    return [p for i, p in enumerate(pts) if turn(i)]


def _num(v):
    return round(float(v), 1)


def export_dims(m, path):
    H = m.project["heights"]
    floor = H["floor"]["value"]
    ceil, ceil_exact = H["ceiling"]["value"], H["ceiling"].get("src") in KNOWN
    over = H.get("ceiling_overrides") or {}
    rail = (H.get("railing") or {}).get("value", 0)
    spans = {frozenset(p) for p in m.measured_spans}
    known = lambda A, B: any(frozenset((a, b)) in spans for a in A for b in B)

    rooms = []
    for r in m.rooms.values():
        pts = _corners(r.poly)
        edges = []
        for i, a in enumerate(pts):
            b = pts[(i + 1) % len(pts)]
            L = math.dist(a, b)
            d = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
            strip = LineString([a, b]).buffer(1, cap_style="flat")
            walls = [w for w in m.walls.values() if strip.intersection(w.poly).area > 1]
            z0 = floor + r.floor
            if walls and all(w.type == "railing" for w in walls):
                z1, h_exact = floor + rail, False
            else:
                z1, h_exact = floor + over.get(r.id, ceil), ceil_exact and not r.outdoor and r.id not in over
            for bl in m.blocks:                    # балка вдоль всей грани: высота стены — до её низа
                if bl["z0"] > 0 and strip.intersection(Polygon(bl["points"])).area > 0.5 * L:
                    z1, h_exact = floor + bl["z0"], bl.get("src") in KNOWN
            ops = []
            for o in m.openings.values():
                if o.wall not in [w.id for w in walls]: continue
                q = [((x - a[0]) * d[0] + (y - a[1]) * d[1], (y - a[1]) * d[0] - (x - a[0]) * d[1]) for x, y in o.seg.coords]
                s0, s1 = sorted((q[0][0], q[-1][0]))
                T = m.walls[o.wall].thickness
                if any(abs(t) > T / 2 + 1 for _, t in q) or s0 < -1 or s1 > L + 1: continue   # на другом участке ломаной стены
                ok = lambda f: o.src in KNOWN and f not in o.assumed
                ops.append({"id": o.id, "s0": _num(s0), "s1": _num(s1), "z0": _num(floor + o.sill), "z1": _num(floor + o.sill + o.height),
                            "width_exact": ok("width"), "height_exact": ok("height"), "sill_exact": ok("sill")})
            ops.sort(key=lambda o: o["s0"])
            edges.append({"a": [_num(v) for v in a], "b": [_num(v) for v in b], "len": _num(L), "z0": _num(z0), "z1": _num(z1),
                          "height_exact": h_exact, "walls": [w.id for w in walls], "openings": ops})
        for i, e in enumerate(edges):
            prev, nxt = edges[i - 1]["walls"], edges[(i + 1) % len(edges)]["walls"]
            e["exact"] = known(prev, nxt)
            for o in e["openings"]:
                o["before_exact"], o["after_exact"] = known([o["id"]], prev), known([o["id"]], nxt)
        rooms.append({"id": r.id, "name": r.name, "edges": edges})
    path.write_text(json.dumps({"units": "mm", "rooms": rooms, "items": _items(m), "measured_spans": m.measured_spans}, ensure_ascii=False, indent=1))
