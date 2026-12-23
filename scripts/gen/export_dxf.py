"""Export Model → DXF (R2010, mm). Same layer scheme as stage 5."""
import math, shutil, pathlib
import numpy as np
import ezdxf
from ezdxf import units
from ezdxf.enums import TextEntityAlignment, MTextEntityAlignment
from shapely.geometry import MultiPolygon, Polygon
from shapely.ops import substring
from .model import Model, walls_by_type, wall_frame_at, in_default_variant, option_defaults, ROOT

LAYERS = {  # name: (ACI colour, linetype, lineweight 1/100 mm, description)
    "A-WALL-EXT":   (1, "CONTINUOUS", 50, "Наружные стены"),
    "A-WALL-INT":   (5, "CONTINUOUS", 35, "Перегородки"),
    "A-WALL-PARTY": (6, "CONTINUOUS", 50, "Стены к соседям"),
    "A-WALL-HATCH": (8, "CONTINUOUS", 0,  "Заливка стен (для вида)"),
    "A-DOOR":       (30, "CONTINUOUS", 25, "Двери: полотно и дуга"),
    "A-GLAZ":       (4, "CONTINUOUS", 25, "Окна и раздвижные двери"),
    "A-OPEN":       (3, "DASHED", 13, "Контуры проёмов"),
    "A-RAIL":       (40, "CONTINUOUS", 25, "Ограждения балконов"),
    "A-BEAM":       (2, "DASHED", 25, "Балки и короба под потолком (над разрезом)"),
    "A-FURN-BUILT": (32, "CONTINUOUS", 25, "Встроенная мебель (шкафы, кухня)"),
    "A-FURN":       (34, "CONTINUOUS", 18, "Мебель (отдельностоящая)"),
    "A-EQPM":       (150, "CONTINUOUS", 18, "Бытовая техника"),
    "A-AREA":       (3, "CONTINUOUS", 13, "Контуры помещений"),
    "A-AREA-IDEN":  (7, "CONTINUOUS", 18, "Названия и площади"),
    "S-GRID":       (1, "DASHDOT", 13, "Оси"),
    "S-GRID-IDEN":  (1, "CONTINUOUS", 18, "Марки осей"),
    "X-SCAN":       (7, "CONTINUOUS", 0, "Подложка-скан"),
}
WALL_LAYER = {"ext": "A-WALL-EXT", "party": "A-WALL-PARTY", "int": "A-WALL-INT", "railing": "A-RAIL"}

# scan underlay calibration (stage 3/4): grid lines in crop px of stages/03_crop/02_crop_gray.png
SCAN = ROOT / "stages/03_crop/02_crop_gray.png"
SCAN_GX = [1198, 1581, 1969, 2423]; SCAN_GY = [765, 1301, 1781]


def _doc():
    doc = ezdxf.new("R2010", setup=True)
    doc.units = units.MM
    doc.header["$INSUNITS"] = 4; doc.header["$MEASUREMENT"] = 1
    if "Arial" not in doc.styles: doc.styles.add("Arial", font="arial.ttf")
    for name, (col, lt, lw, desc) in LAYERS.items():
        lay = doc.layers.add(name, color=col, linetype=lt); lay.dxf.lineweight = lw; lay.description = desc
    return doc


def _polys(g):
    if g.is_empty: return []
    return list(g.geoms) if isinstance(g, MultiPolygon) else [g]


def _add_poly(msp, g, layer, hatch=False):
    for pg in _polys(g):
        for r in [pg.exterior] + list(pg.interiors):
            msp.add_lwpolyline(list(r.coords)[:-1], close=True, dxfattribs={"layer": layer})
        if hatch:
            h = msp.add_hatch(color=8, dxfattribs={"layer": "A-WALL-HATCH"})
            h.paths.add_polyline_path(list(pg.exterior.coords)[:-1], is_closed=True, flags=ezdxf.const.BOUNDARY_PATH_EXTERNAL)
            for r in pg.interiors: h.paths.add_polyline_path(list(r.coords)[:-1], is_closed=True)


def _ang(v): return math.degrees(math.atan2(v[1], v[0])) % 360


def _text(msp, s, pt, h, layer):
    msp.add_text(s, height=h, dxfattribs={"layer": layer, "style": "Arial"}).set_placement(pt, align=TextEntityAlignment.MIDDLE_CENTER)


def export_dxf(m: Model, path: pathlib.Path, with_scan=False):
    doc = _doc(); msp = doc.modelspace()

    if with_scan:  # first → lowest in draw order
        import cv2
        dst = path.parent / "scan_underlay.png"; shutil.copy(SCAN, dst)
        H, W = cv2.imread(str(SCAN), 0).shape
        gx = list(m.project["grid"]["x"].values()); gy = list(m.project["grid"]["y"].values())
        ax, bx = np.polyfit(SCAN_GX, gx, 1); ay, by = np.polyfit(SCAN_GY, gy, 1)   # mm per px (ay < 0)
        idef = doc.add_image_def(filename=dst.name, size_in_pixel=(W, H))
        msp.add_image(idef, insert=(bx + ax * -0.5, by + ay * (H - 0.5)), size_in_units=(W * ax, -H * ay),
                      rotation=0, dxfattribs={"layer": "X-SCAN"})
        doc.layers.get("X-SCAN").dxf.plot = 0

    # walls (plan view, openings cut)
    for t, g in walls_by_type(m, cut=True).items():
        _add_poly(msp, g, WALL_LAYER[t], hatch=(t != "railing"))

    # blocks (beams, boxes under the ceiling): dashed outline + id
    for b in m.blocks:
        msp.add_lwpolyline([tuple(p) for p in b["points"]], close=True, dxfattribs={"layer": "A-BEAM", "ltscale": 10})
        xs = [p[0] for p in b["points"]]; ys = [p[1] for p in b["points"]]
        _text(msp, f'{b["id"]} низ {b["z0"]:.0f}', ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), 80, "A-BEAM")

    # openings
    for o in m.openings.values():
        w = m.walls[o.wall]; t = w.thickness
        _add_poly(msp, o.seg.buffer(t / 2, cap_style="flat", join_style="mitre"), "A-OPEN")
        c = o.seg.interpolate(0.5, normalized=True)
        _text(msp, o.id, (c.x, c.y), 80, "A-OPEN")
        if o.template == "window":
            for k in (-t / 2, t / 2, -25, 25):
                msp.add_lwpolyline(list(o.seg.offset_curve(k).coords), dxfattribs={"layer": "A-GLAZ"})
        elif o.template == "door_sliding":
            pw = o.width * 0.55
            for (a, b, k) in ((o.offset, o.offset + pw, -30), (o.offset + o.width - pw, o.offset + o.width, 30)):
                s = substring(w.axis, a, b)
                for kk in (k - 15, k + 15):
                    msp.add_lwpolyline(list(s.offset_curve(kk).coords), dxfattribs={"layer": "A-GLAZ"})
        else:  # swing door
            sh = o.offset if o.hinge == "start" else o.offset + o.width
            P, d, n = wall_frame_at(w, sh)
            sg = 1 if o.swing == "left" else -1
            F = (P[0] + sg * n[0] * t / 2, P[1] + sg * n[1] * t / 2)
            openv = (sg * n[0], sg * n[1])
            closedv = d if o.hinge == "start" else (-d[0], -d[1])
            msp.add_line(F, (F[0] + openv[0] * o.width, F[1] + openv[1] * o.width), dxfattribs={"layer": "A-DOOR"})
            a1, a2 = _ang(closedv), _ang(openv)
            s_, e_ = (a1, a2) if (a2 - a1) % 360 <= 180 else (a2, a1)
            msp.add_arc(F, o.width, s_, e_, dxfattribs={"layer": "A-DOOR"})

    # built-in furniture: outline + diagonal (as drawn on the permit plan)
    for b in m.builtin:
        if b.get("type") == "slab": continue                       # countertop = same outline as the cabinets
        x0, y0, x1, y1 = b["rect"]
        upper = b.get("z0", 0) > 1000                              # wall cabinets → dashed, no diagonal
        att = {"layer": "A-FURN-BUILT", **({"linetype": "DASHED", "ltscale": 10} if upper else {})}
        msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs=att)
        if not upper and b.get("type") != "sink": msp.add_line((x0, y1), (x1, y0), dxfattribs={"layer": "A-FURN-BUILT"})

    # free-standing furniture: outline of every part
    defs = option_defaults(m.furniture + m.appliances)
    for items, layer in ((m.furniture, "A-FURN"), (m.appliances, "A-EQPM")):
        for f in items:
            for part in f.get("parts", []):
                if not in_default_variant(f, part, defs): continue           # другой вариант (галочка в просмотрщике)
                if "outline" in part:                                  # деталь по линии (path) — её контур
                    msp.add_lwpolyline([tuple(p) for p in part["outline"]], close=True, dxfattribs={"layer": layer})
                    continue
                x0, y0, x1, y1 = part["rect"]
                msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": layer})

    # rooms
    for r in m.rooms.values():
        _add_poly(msp, r.poly, "A-AREA")
        mt = msp.add_mtext(f"{r.name}\\P{r.poly.area / 1e6:.2f} м²",
                           dxfattribs={"layer": "A-AREA-IDEN", "style": "Arial", "char_height": 120})
        mt.set_location(r.label_pt, attachment_point=MTextEntityAlignment.MIDDLE_CENTER)

    # grid
    grid = m.project.get("grid") or {}                    # у кладовки осей нет
    xs, ys = grid.get("x") or {}, grid.get("y") or {}
    allw = [w.poly for w in m.walls.values()]
    minx = min(g.bounds[0] for g in allw) - 1000; maxx = max(g.bounds[2] for g in allw) + 1000
    miny = min(g.bounds[1] for g in allw) - 1000; maxy = max(g.bounds[3] for g in allw) + 1000
    for nme, x in xs.items():
        msp.add_line((x, miny), (x, maxy), dxfattribs={"layer": "S-GRID", "ltscale": 20})
        msp.add_circle((x, maxy + 500), 225, dxfattribs={"layer": "S-GRID-IDEN"}); _text(msp, str(nme), (x, maxy + 500), 200, "S-GRID-IDEN")
    for nme, y in ys.items():
        msp.add_line((minx, y), (maxx, y), dxfattribs={"layer": "S-GRID", "ltscale": 20})
        msp.add_circle((minx - 500, y), 225, dxfattribs={"layer": "S-GRID-IDEN"}); _text(msp, str(nme), (minx - 500, y), 200, "S-GRID-IDEN")

    aud = doc.audit()
    doc.saveas(path)
    return len(aud.errors)
