"""Export Model → geometry.json: plain polygons + heights per layer, consumed by the Blender script.

Blender's bundled Python has no shapely, so all 2D geometry is resolved here.
Each layer is a separate top-level key so the 3D side can rebuild layers independently.
"""
import json, hashlib, pathlib
from shapely.geometry import MultiPolygon, Polygon, Point, box
from shapely.ops import unary_union
from .model import Model, wall_frame_at


def _rings(g):
    polys = list(g.geoms) if isinstance(g, MultiPolygon) else [g]
    return [{"outer": [list(map(lambda v: round(v, 1), c)) for c in list(p.exterior.coords)[:-1]],
             "holes": [[list(map(lambda v: round(v, 1), c)) for c in list(r.coords)[:-1]] for r in p.interiors]}
            for p in polys if not p.is_empty]


def _hash(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def _skirting(m: Model, floor: float):
    """Skirting strip along every room's perimeter (minus excluded rooms), cut at door openings
    and under floor-standing built-ins (wardrobes, kitchen base units, fridge niche).
    Outdoor rooms (balconies): only along real walls, not along railings."""
    sk = m.skirting
    if not sk: return []
    t, h = float(sk["thickness"]), float(sk["height"])
    skip = set(sk.get("exclude_rooms", []) or [])
    # a door with a casing: cut just past it, so the strip of an adjacent wall runs up to the casing
    past = lambda o: max(t, o.casing["thickness"]) + 1 if o.casing else t + 20
    gaps = [o.seg.buffer(m.walls[o.wall].thickness / 2 + past(o), cap_style="flat", join_style="mitre")
            for o in m.openings.values() if o.sill == 0]
    for o in m.openings.values():                     # door casings: the strip stops at their outer edges
        cs = o.casing
        if not cs or o.sill != 0: continue
        w = m.walls[o.wall]
        (sx, sy), (dx, dy), (nx, ny) = wall_frame_at(w, o.offset)
        P = lambda u, v: (sx + u * dx + v * nx, sy + u * dy + v * ny)
        fw = m.project.get("frame", {}).get("width", 50)
        ua, ub = fw - cs["gap"] - cs["start"], o.width - fw + cs["gap"] + cs["end"]
        for sg in {"left": (1,), "right": (-1,), "both": (1, -1)}[cs["side"]]:
            va, vb = 0, sg * (w.thickness / 2 + max(t, cs["thickness"]) + 1)
            gaps.append(Polygon([P(ua, va), P(ub, va), P(ub, vb), P(ua, vb)]))
    gaps += [box(*b["rect"]) for b in m.builtin if b.get("z0", 0) == 0 and b.get("type") != "slab"]
    cut = unary_union(gaps) if gaps else None
    # recessed frames (reveal): skirting also runs along both reveal jambs, from the frame out to the room face
    # (+ t past the face to close the outer corner with the room strip). The slim frame (depth fd) leaves a reveal
    # on the other side too (T − depth − fd, e.g. the balcony side of D8) — skirting there as well, if deeper than t
    fd = m.project.get("frame", {}).get("depth", 70)
    jambs = {}
    for o in m.openings.values():
        rv = o.reveal
        if not rv or o.sill != 0: continue
        w = m.walls[o.wall]; T = w.thickness
        (sx, sy), (dx, dy), (nx, ny) = wall_frame_at(w, o.offset)
        P = lambda u, v: (sx + u * dx + v * nx, sy + u * dy + v * ny)
        s0 = 1 if rv["side"] == "left" else -1
        for sg, depth in ((s0, rv["depth"]), (-s0, T - rv["depth"] - fd)):
            if depth <= t: continue
            va, vb = sg * (T / 2 - depth), sg * (T / 2 + t)
            rid = next((r.id for r in m.rooms.values() if r.poly.buffer(1).contains(Point(P(o.width / 2, sg * (T / 2 + 50))))), None)
            if not rid or rid in skip: continue
            for u0, u1 in ((0, t), (o.width - t, o.width)):
                jambs.setdefault(rid, []).append(Polygon([P(u0, va), P(u1, va), P(u1, vb), P(u0, vb)]))
    solid = unary_union([w.poly for w in m.walls.values() if w.type != "railing"]).buffer(t + 1, join_style="mitre")
    out = []
    for r in m.rooms.values():
        if r.id in skip: continue
        strip = r.poly.difference(r.poly.buffer(-t, join_style="mitre"))
        if r.outdoor: strip = strip.intersection(solid)
        if cut is not None: strip = strip.difference(cut)
        if r.id in jambs: strip = unary_union([strip] + jambs[r.id])
        strip = strip.buffer(0)
        if strip.is_empty: continue
        out.append({"id": f"SK_{r.id}", "type": "skirting", "group": "Плинтус", "room": r.id,
                    "desc": f"Плинтус, {r.name}", "polygons": _rings(strip), "z0": floor + r.floor, "z1": floor + r.floor + h,
                    "src": sk.get("src", ""), "assumed": sk.get("assumed", [])})
    return out


def _threshold(m: Model, o, w, floor: float):
    """Floor inside a door opening. Same floor level on both sides → one flat piece.
    Different levels (e.g. balcony 15 lower) → split at the frame (at its reveal-side face if the frame is recessed,
    else at the wall axis); the higher piece gets base = lower level, so the 3D side builds a solid step."""
    T = w.thickness
    (sx, sy), (dx, dy), (nx, ny) = wall_frame_at(w, o.offset)
    P = lambda u, v: (sx + u * dx + v * nx, sy + u * dy + v * ny)
    def side_floor(sg):
        pt = Point(P(o.width / 2, sg * (T / 2 + 50)))
        r = next((r for r in m.rooms.values() if r.poly.buffer(1).contains(pt)), None)
        return r.floor if r else 0.0
    fl, fr = side_floor(1), side_floor(-1)
    rv = o.reveal
    # sliding glass door: its black bottom track is sunk flush into the floor → no tile under the frame
    track = None
    if o.template == "door_sliding" and o.sash:
        fd = m.project.get("frame", {}).get("depth", 70)
        vc = (1 if rv["side"] == "left" else -1) * (T / 2 - rv["depth"] - fd / 2) if rv else 0.0
        track = Polygon([P(0, vc - fd / 2), P(o.width, vc - fd / 2), P(o.width, vc + fd / 2), P(0, vc + fd / 2)])
    cut = lambda g: g.difference(track) if track is not None else g
    if fl == fr:
        return [{**g, "z": floor + fl} for g in _rings(cut(o.seg.buffer(T / 2, cap_style="flat", join_style="mitre")))]
    vs = (1 if rv["side"] == "left" else -1) * (T / 2 - rv["depth"]) if rv else 0.0
    lo = floor + min(fl, fr)
    parts = ((Polygon([P(0, vs), P(o.width, vs), P(o.width, T / 2), P(0, T / 2)]), fl),
             (Polygon([P(0, -T / 2), P(o.width, -T / 2), P(o.width, vs), P(0, vs)]), fr))
    return [{**g, "z": floor + f, "base": lo} for poly, f in parts for g in _rings(cut(poly))]


def _roofs(m: Model, z0: float, thickness: float):
    """Roof slab over covered balconies. Outline: the balcony plus its railings, cut along the outer face of the
    railing glass (12 mm on the railing axis) — so on the open sides the slab edge follows the glass exactly;
    where the balcony meets real walls the slab rests on them."""
    out = []
    for r in m.rooms.values():
        if not (r.outdoor and r.roof): continue
        rails = [w for w in m.walls.values() if w.type == "railing" and w.poly.intersects(r.poly.buffer(1))]
        g = unary_union([r.poly] + [w.poly for w in rails])
        inside = r.poly.representative_point()
        for w in rails:
            pts = list(w.axis.coords)
            for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
                L = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
                dx, dy = (x1 - x0) / L, (y1 - y0) / L
                nx, ny = -dy, dx                                     # pick the normal pointing away from the balcony
                if (inside.x - x0) * nx + (inside.y - y0) * ny > 0: nx, ny = -nx, -ny
                e, v0, v1 = 1000, 6, w.thickness + 1000             # strip beyond the glass, extended past both ends
                P = lambda u, v: (x0 + u * dx + v * nx, y0 + u * dy + v * ny)
                g = g.difference(Polygon([P(-e, v0), P(L + e, v0), P(L + e, v1), P(-e, v1)]))
        g = g.buffer(0)
        out.append({"id": f"ROOF_{r.id}", "room": r.id, "name": r.name, "polygons": _rings(g),
                    "z0": z0, "z1": z0 + thickness})
    return out


def _leaf_stop(m: Model, o):
    """Glazed leaf opens only to leaf_stop.angle in some variants of a furniture choice option: the option's full
    description goes along (the viewer builds the switch from any part that carries it, whichever comes first)."""
    ls = o.leaf_stop
    if not ls:
        return None
    opt = next(f["option"] for f in m.furniture + m.appliances if (f.get("option") or {}).get("id") == ls["option"])
    return {"option": opt["id"], "label": opt.get("label", opt["id"]), "default": opt["default"],
            "choices": [[c["id"], c.get("label", c["id"])] for c in opt["choices"]],
            "when": list(ls["when"]), "angle": ls["angle"]}


def export_geometry(m: Model, path: pathlib.Path):
    H = m.project["heights"]
    floor = H["floor"]["value"]; ceil = H["ceiling"]["value"]; rail = H.get("railing", {}).get("value", 1000)   # ограждений может не быть
    curb = H.get("railing_curb", {}).get("value", rail)
    over = H.get("ceiling_overrides", {}) or {}
    wall_z0 = floor + min([0.0] + [r.floor for r in m.rooms.values()])   # walls reach down to the lowest room floor

    # 3D: each wall gets its own non-overlapping piece (priority ext > party > int > railing, then file order)
    order = sorted(m.walls.values(), key=lambda w: ("ext", "party", "int", "railing").index(w.type))
    taken, resolved = None, {}
    for w in order:
        g = w.poly if taken is None else w.poly.difference(taken)
        resolved[w.id] = g.buffer(0)
        taken = w.poly if taken is None else taken.union(w.poly)
    shell = {
        "walls": [{"id": w.id, "type": w.type, "desc": w.desc, "thickness": w.thickness, "src": w.src,
                   "z0": wall_z0, "z1": floor + (rail if w.type == "railing" else ceil),
                   **({"curb_z1": floor + curb} if w.type == "railing" else {}),
                   "polygons": _rings(resolved[w.id])} for w in m.walls.values()],
        "rooms": [{"id": r.id, "name": r.name, "outdoor": r.outdoor, "area_m2": round(r.poly.area / 1e6, 2),
                   "floor_z": floor + r.floor, "ceiling_z": None if r.outdoor else floor + over.get(r.id, ceil),
                   "polygons": _rings(r.poly)} for r in m.rooms.values()],
        "roofs": _roofs(m, floor + ceil, H.get("balcony_roof", {}).get("value", 200)),
        "blocks": [{**b, "z0": floor + b["z0"], "z1": floor + b["z1"]} for b in m.blocks],
        "assumed": {k: v.get("src") == "assumed" for k, v in H.items() if isinstance(v, dict) and "src" in v},
    }
    openings = []
    for o in m.openings.values():
        w = m.walls[o.wall]
        P0, d, n = wall_frame_at(w, o.offset)
        openings.append({
            "id": o.id, "wall": o.wall, "template": o.template, "desc": o.desc,
            "width": o.width, "height": o.height, "sill": o.sill, "z0": floor + o.sill, "z1": floor + o.sill + o.height,
            "hinge": o.hinge, "swing": o.swing, "assumed": o.assumed, "src": o.src,
            "wall_thickness": w.thickness, "start": [round(v, 1) for v in P0], "dir": [round(v, 6) for v in d],
            "normal": [round(v, 6) for v in n],
            "glass": o.glass, "leaf": o.leaf, "leaf_angle": o.leaf_angle, "leaf_stop": _leaf_stop(m, o), "slide": o.slide, "reveal": o.reveal,
            "windowsill": o.windowsill, "sash": o.sash, "handle": o.handle, "transoms": o.transoms,
            **({"frame_sill": o.frame_sill} if o.frame_sill else {}),     # порог рамы (только если задан)
            **({"louver": o.louver} if o.louver else {}),                 # полотно-жалюзи (только если задано)
            **({"casing": o.casing} if o.casing else {}),                 # наличник (только если задан)
            # floor inside door openings (seamless tile between rooms; a step if the floors differ)
            "threshold": _threshold(m, o, w, floor) if o.sill == 0 else [],
            "footprint": _rings(o.seg.buffer(w.thickness / 2, cap_style="flat", join_style="mitre")),
            # boolean cutter: 20 mm wider than the wall on each side, 20 mm below the floor for doors,
            # down to the windowsill underside if there is one (the board fills the bottom of the hole)
            "cutter": _rings(o.seg.buffer(w.thickness / 2 + 20, cap_style="flat", join_style="mitre")),
            "cutter_z0": floor + o.sill - (20 if o.sill == 0 else (o.windowsill or {}).get("thickness", 0)), "cutter_z1": floor + o.sill + o.height,
        })
    openings = {"items": openings, "frame": m.project.get("frame", {"width": 50, "depth": 70}),
                "highlight_assumed": bool(m.project.get("highlight_assumed", False))}
    builtin = []
    for b in m.builtin:
        rc = over.get(b.get("room"), ceil)
        z0 = floor + b.get("z0", 0)
        if b.get("type") == "niche":
            z1 = z0 + b["niche_height"] + b["top_height"]
        else:
            z1 = floor + rc if b.get("height", "ceiling") == "ceiling" else z0 + b["height"]
        builtin.append({**b, "z0": z0, "z1": z1, "assumed": b.get("assumed", [])})
    builtin += _skirting(m, floor)
    layers = {"shell": shell, "openings": openings, "builtin": builtin, "furniture": m.furniture,
              "appliances": m.appliances,
              "finish": m.finish}
    out = {"units": "mm", "up": "Z", "origin": (m.project.get("project") or {}).get("origin", "grid 1A x A"),
           # камеры рендеров Blender (00_project.yaml → views); нет — камеры квартиры по умолчанию
           **({"views": m.project["views"]} if m.project.get("views") else {}),
           "layer_hash": {k: _hash(v) for k, v in layers.items()}, **layers}
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return out["layer_hash"]
