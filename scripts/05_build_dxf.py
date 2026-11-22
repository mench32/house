"""Stage 5: build DXF of apartment 205 from data/apt205_takeoff.json.

Units: mm. Origin: grid 1A × A. Orientation as on the sheet (sheet up = +Y).
Outputs (in OUT dir):
  apt205_plan.dxf            – clean drawing (no raster)
  apt205_plan_with_scan.dxf  – same + scan underlay on layer X-SCAN (references scan_underlay.png)
"""
import json, math, shutil, sys, pathlib
import numpy as np
import ezdxf
from ezdxf import units
from shapely.geometry import box, Polygon, MultiPolygon
from shapely.ops import unary_union

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "stages/05_dxf"
OUT.mkdir(parents=True, exist_ok=True)
T = json.loads((ROOT / "data/legacy/apt205_takeoff_v2.json").read_text())

# sheet cm (x east, y down) -> DXF mm (x east, y up)
def P(x, y): return (x * 10.0, -y * 10.0)

LAYERS = {  # name: (ACI colour, linetype, lineweight 1/100 mm, description)
    "A-WALL-EXT":   (1, "CONTINUOUS", 50, "Наружные стены 25 см"),
    "A-WALL-INT":   (5, "CONTINUOUS", 35, "Перегородки 10 см"),
    "A-WALL-PARTY": (6, "CONTINUOUS", 50, "Стены к соседям 25 см"),
    "A-WALL-HATCH": (8, "CONTINUOUS", 0,  "Заливка стен (для вида)"),
    "A-DOOR":       (30, "CONTINUOUS", 25, "Двери: полотно и дуга"),
    "A-GLAZ":       (4, "CONTINUOUS", 25, "Окна и раздвижные двери"),
    "A-OPEN":       (3, "DASHED", 13, "Контуры проёмов (для 3D)"),
    "A-RAIL":       (40, "CONTINUOUS", 25, "Ограждения балконов"),
    "A-AREA":       (3, "CONTINUOUS", 13, "Контуры помещений"),
    "A-AREA-IDEN":  (7, "CONTINUOUS", 18, "Названия и площади"),
    "S-GRID":       (1, "DASHDOT", 13, "Оси"),
    "S-GRID-IDEN":  (1, "CONTINUOUS", 18, "Марки осей"),
    "X-SCAN":       (7, "CONTINUOUS", 0, "Подложка-скан"),
}


def new_doc():
    doc = ezdxf.new("R2010", setup=True)
    doc.units = units.MM
    doc.header["$INSUNITS"] = 4
    doc.header["$MEASUREMENT"] = 1
    if "Arial" not in doc.styles:
        doc.styles.add("Arial", font="arial.ttf")
    for name, (col, lt, lw, desc) in LAYERS.items():
        lay = doc.layers.add(name, color=col, linetype=lt)
        lay.dxf.lineweight = lw
        lay.description = desc
    return doc


def add_poly(msp, geom, layer, hatch_layer=None):
    """Add shapely (Multi)Polygon as closed LWPOLYLINEs (exterior + holes)."""
    polys = geom.geoms if isinstance(geom, MultiPolygon) else [geom]
    n = 0
    for pg in polys:
        rings = [pg.exterior] + list(pg.interiors)
        for r in rings:
            pts = [P(x, y) for x, y in list(r.coords)[:-1]]
            msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer}); n += 1
        if hatch_layer:
            h = msp.add_hatch(color=8, dxfattribs={"layer": hatch_layer})
            h.paths.add_polyline_path([P(x, y) for x, y in list(pg.exterior.coords)[:-1]], is_closed=True,
                                      flags=ezdxf.const.BOUNDARY_PATH_EXTERNAL)
            for r in pg.interiors:
                h.paths.add_polyline_path([P(x, y) for x, y in list(r.coords)[:-1]], is_closed=True)
    return n


def build(with_scan):
    doc = new_doc(); msp = doc.modelspace()
    # --- scan underlay ---
    if with_scan:
        src = ROOT / "stages/03_crop/02_crop_gray.png"
        dst = OUT / "scan_underlay.png"; shutil.copy(src, dst)
        import cv2
        H, W = cv2.imread(str(src), 0).shape
        GXp = [1198, 1581, 1969, 2423]; GYp = [765, 1301, 1781]   # grid lines in crop px (stage 4)
        ax, bx = np.polyfit(GXp, list(T["grid"]["x"].values()), 1)            # cm per px
        ay, by_ = np.polyfit(GYp, list(T["grid"]["y"].values()), 1)
        idef = doc.add_image_def(filename=dst.name, size_in_pixel=(W, H))
        ins = P(bx + ax * -0.5, by_ + ay * (H - 0.5))               # bottom-left corner
        msp.add_image(idef, insert=ins, size_in_units=(W * ax * 10, H * ay * 10), rotation=0,
                      dxfattribs={"layer": "X-SCAN"})
        doc.layers.get("X-SCAN").dxf.plot = 0


    walls = {w["id"]: w for w in T["walls"]}

    # --- opening footprints (cut through full wall thickness) ---
    cuts = {}
    for o in T["openings"]:
        w = walls[o["wall"]]
        if o["along"] == "x": cuts[o["id"]] = box(o["from"], w["y"][0], o["to"], w["y"][1])
        else:                 cuts[o["id"]] = box(w["x"][0], o["from"], w["x"][1], o["to"])
    all_cuts = unary_union(list(cuts.values()))

    # --- walls by type, priority ext > party > int (no overlaps between layers) ---
    by = {t: unary_union([box(w["x"][0], w["y"][0], w["x"][1], w["y"][1]) for w in T["walls"] if w["type"] == t])
          for t in ("ext", "party", "int")}
    ext = by["ext"]
    party = by["party"].difference(ext)
    intw = by["int"].difference(ext).difference(party)
    stats = {}
    for t, g, lay in (("ext", ext, "A-WALL-EXT"), ("party", party, "A-WALL-PARTY"), ("int", intw, "A-WALL-INT")):
        g = g.difference(all_cuts).buffer(0)
        stats[t] = {"polylines": add_poly(msp, g, lay, "A-WALL-HATCH"), "area_m2": round(g.area / 1e4, 2)}

    # --- openings ---
    for o in T["openings"]:
        w = walls[o["wall"]]; c = cuts[o["id"]]
        add_poly(msp, c, "A-OPEN")
        a, b = o["from"], o["to"]; width = b - a
        if o["along"] == "x":
            f0, f1 = w["y"]                       # wall faces
            line = lambda s, t, k: msp.add_line(P(s, t), P(k, t), dxfattribs={"layer": "A-GLAZ"})
        else:
            f0, f1 = w["x"]
            line = lambda s, t, k: msp.add_line(P(t, s), P(t, k), dxfattribs={"layer": "A-GLAZ"})
        mid = (f0 + f1) / 2
        if o["type"] == "window":
            for t in (f0, f1, mid - 2.5, mid + 2.5):
                line(a, t, b)
        elif "sliding" in o["type"]:
            # two panels, each ~55% of width, offset 3 cm either side of wall centre
            pw = width * 0.55
            for (s, k, t) in ((a, a + pw, mid - 3), (b - pw, b, mid + 3)):
                line(s, t - 1.5, k); line(s, t + 1.5, k)
        else:  # swing door
            hinge_at = a if o["hinge"] == "from" else b
            face = f0 if o["swing"] == "minus" else f1
            sgn = -1 if o["swing"] == "minus" else 1
            closed_dir = 1 if o["hinge"] == "from" else -1      # direction along wall from hinge to free end
            if o["along"] == "x":
                hx, hy = hinge_at, face
                tip = (hx, hy + sgn * width)
                msp.add_line(P(hx, hy), P(*tip), dxfattribs={"layer": "A-DOOR"})
                a_closed = 0 if closed_dir > 0 else 180          # in DXF (y up) degrees
                a_open = -90 if sgn > 0 else 90                  # sheet +y = DXF -y
            else:
                hx, hy = face, hinge_at
                tip = (hx + sgn * width, hy)
                msp.add_line(P(hx, hy), P(*tip), dxfattribs={"layer": "A-DOOR"})
                a_closed = -90 if closed_dir > 0 else 90
                a_open = 0 if sgn > 0 else 180
            s_ang, e_ang = sorted([a_closed, a_open])
            if e_ang - s_ang > 180: s_ang, e_ang = e_ang, s_ang + 360
            msp.add_arc(P(hx, hy), width * 10, s_ang, e_ang, dxfattribs={"layer": "A-DOOR"})
        cx, cy = c.centroid.x, c.centroid.y
        msp.add_text(o["id"], height=80, dxfattribs={"layer": "A-OPEN", "style": "Arial"}).set_placement(
            P(cx, cy), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)

    # --- railings ---
    for e in T["open_edges"]:
        add_poly(msp, box(e["x"][0], e["y"][0], e["x"][1], e["y"][1]), "A-RAIL")

    # --- rooms ---
    rooms_out = []
    for r in T["rooms"]:
        g = unary_union([box(*rc) for rc in r["rects"]])
        add_poly(msp, g, "A-AREA")
        x0, y0, x1, y1 = r["rects"][0]
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        txt = f'{r["name"]}\\P{g.area/1e4:.2f} м²'
        m = msp.add_mtext(txt, dxfattribs={"layer": "A-AREA-IDEN", "style": "Arial", "char_height": 120})
        m.set_location(P(cx, cy), attachment_point=ezdxf.enums.MTextEntityAlignment.MIDDLE_CENTER)
        rooms_out.append((r["id"], round(g.area / 1e4, 2)))

    # --- grid ---
    gx, gy = T["grid"]["x"], T["grid"]["y"]
    xmin, xmax, ymin, ymax = -150, 1190, -250, 1000
    for n, x in gx.items():
        msp.add_line(P(x, ymin), P(x, ymax), dxfattribs={"layer": "S-GRID", "ltscale": 20})
        msp.add_circle(P(x, ymin - 50), 225, dxfattribs={"layer": "S-GRID-IDEN"})
        msp.add_text(n, height=200, dxfattribs={"layer": "S-GRID-IDEN", "style": "Arial"}).set_placement(
            P(x, ymin - 50), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
    for n, y in gy.items():
        msp.add_line(P(xmin, y), P(xmax, y), dxfattribs={"layer": "S-GRID", "ltscale": 20})
        msp.add_circle(P(xmin - 50, y), 225, dxfattribs={"layer": "S-GRID-IDEN"})
        msp.add_text(n, height=200, dxfattribs={"layer": "S-GRID-IDEN", "style": "Arial"}).set_placement(
            P(xmin - 50, y), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)

    return doc, stats, rooms_out


if __name__ == "__main__":
    for with_scan, name in ((False, "apt205_plan.dxf"), (True, "apt205_plan_with_scan.dxf")):
        doc, stats, rooms = build(with_scan)
        auditor = doc.audit()
        doc.saveas(OUT / name)
        print(name, "audit errors:", len(auditor.errors), "fixes:", len(auditor.fixes))
    print("walls:", stats)
    print("rooms:", rooms)
