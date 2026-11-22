"""Stage 6: compare two DXF files layer by layer (polygon areas, symmetric difference, arcs/lines)."""
import sys, ezdxf, collections
from shapely.geometry import Polygon, LineString
from shapely.ops import unary_union
def load(p):
    msp = ezdxf.readfile(p).modelspace(); polys = collections.defaultdict(list); other = collections.defaultdict(list)
    for e in msp:
        L = e.dxf.layer
        if e.dxftype() == "LWPOLYLINE" and e.closed:
            polys[L].append(Polygon([(x, y) for x, y, *_ in e.get_points()]))
        elif e.dxftype() == "ARC":
            other[L].append(("ARC", round(e.dxf.center.x), round(e.dxf.center.y), round(e.dxf.radius), round(e.dxf.start_angle) % 360, round(e.dxf.end_angle) % 360))
        elif e.dxftype() in ("LINE", "LWPOLYLINE"):
            pts = [(e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)] if e.dxftype() == "LINE" else [(x, y) for x, y, *_ in e.get_points()]
            other[L].append(LineString(pts))
    return polys, other
a, b = sys.argv[1], sys.argv[2]
pa, oa = load(a); pb, ob = load(b)
print(f"{'layer':14} {'area A m2':>10} {'area B m2':>10} {'symdiff m2':>11}")
worst = 0
for L in sorted(set(pa) | set(pb)):
    ga = unary_union([p.buffer(0) for p in pa.get(L, [])]); gb = unary_union([p.buffer(0) for p in pb.get(L, [])])
    sd = ga.symmetric_difference(gb).area / 1e6; worst = max(worst, sd)
    print(f"{L:14} {ga.area/1e6:10.3f} {gb.area/1e6:10.3f} {sd:11.4f}")
arcs_a = sorted(x for x in oa.get("A-DOOR", []) if isinstance(x, tuple)); arcs_b = sorted(x for x in ob.get("A-DOOR", []) if isinstance(x, tuple))
print("door arcs A:", arcs_a); print("door arcs B:", arcs_b); print("door arcs equal:", arcs_a == arcs_b)
for L in ("A-DOOR", "A-GLAZ"):
    la = unary_union([x for x in oa.get(L, []) if not isinstance(x, tuple)]); lb = unary_union([x for x in ob.get(L, []) if not isinstance(x, tuple)])
    print(f"{L} lines: hausdorff A↔B = {la.hausdorff_distance(lb):.1f} mm")
print("max polygon symdiff m2:", round(worst, 4))
