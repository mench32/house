"""Build / update the 3D model in Blender from build/geometry.json.

    blender --background --python scripts/blender/build_3d.py -- build/geometry.json build/apt205.blend [RENDER_DIR]

- Opens the existing .blend if present (your own cameras/objects are kept), otherwise starts empty.
- Each layer lives in its own top-level collection with the layer hash stored on it.
  A layer is rebuilt only if its hash changed OR a lower layer was rebuilt (dependencies go bottom → top).
- Finish (materials) never rebuilds geometry: it only (re)assigns materials.
Units in geometry.json: mm. Blender scene: metres internally, displayed in mm.
"""
import sys, json, pathlib, math
import bpy, bmesh
from mathutils import Vector
from mathutils.geometry import tessellate_polygon

argv = sys.argv[sys.argv.index("--") + 1:]
GEO, BLEND = pathlib.Path(argv[0]), pathlib.Path(argv[1])
RENDER_DIR = pathlib.Path(argv[2]) if len(argv) > 2 else None
G = json.loads(GEO.read_text())
S = 0.001  # mm → m

LAYER_ORDER = [("shell", "1 Коробка"), ("openings", "2 Проёмы"), ("builtin", "3 Встроенное"), ("furniture", "4 Мебель"),
               ("appliances", "5 Техника")]
SERVICE = "0 Служебное"
CUTTERS = "Вырезы"
BUILDER_VERSION = "30"   # bump when builder code changes → layers rebuild

# ───────────────────────── helpers ─────────────────────────

def signed_area(r):
    return sum(r[i][0] * r[(i + 1) % len(r)][1] - r[(i + 1) % len(r)][0] * r[i][1] for i in range(len(r))) / 2


def prism(name, outer, holes, z0, z1, coll, props=None):
    """Extruded polygon (with holes) from z0 to z1 (mm)."""
    rings = [outer] + list(holes)
    rings = [r if (signed_area(r) > 0) == (k == 0) else r[::-1] for k, r in enumerate(rings)]
    bm = bmesh.new()
    bot = [[bm.verts.new((x * S, y * S, z0 * S)) for x, y in r] for r in rings]
    top = [[bm.verts.new((x * S, y * S, z1 * S)) for x, y in r] for r in rings]
    for b, t in zip(bot, top):
        n = len(b)
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((b[i], b[j], t[j], t[i]))
    tris = tessellate_polygon([[Vector((x, y, 0)) for x, y in r] for r in rings])
    fb = [v for r in bot for v in r]; ft = [v for r in top for v in r]
    for a, b_, c in tris:
        bm.faces.new((ft[a], ft[b_], ft[c])); bm.faces.new((fb[c], fb[b_], fb[a]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bmesh.ops.dissolve_limit(bm, angle_limit=math.radians(0.5), verts=bm.verts, edges=bm.edges)
    return _finish_obj(name, bm, coll, props)


def plane(name, outer, holes, z, coll, flip=False, props=None):
    """Flat polygon at height z (mm). Normal up, or down if flip."""
    rings = [outer] + list(holes)
    rings = [r if (signed_area(r) > 0) == (k == 0) else r[::-1] for k, r in enumerate(rings)]
    bm = bmesh.new()
    if not holes:
        vs = [bm.verts.new((x * S, y * S, z * S)) for x, y in rings[0]]
        bm.faces.new(vs[::-1] if flip else vs)
    else:
        flat = [bm.verts.new((x * S, y * S, z * S)) for r in rings for x, y in r]
        for a, b_, c in tessellate_polygon([[Vector((x, y, 0)) for x, y in r] for r in rings]):
            bm.faces.new((flat[c], flat[b_], flat[a]) if flip else (flat[a], flat[b_], flat[c]))
        bmesh.ops.dissolve_limit(bm, angle_limit=math.radians(0.5), verts=bm.verts, edges=bm.edges)
    return _finish_obj(name, bm, coll, props)


def _world_uv(bm):
    """UV in metres, box-style: faces facing X → (y, z), facing Y → (x, z), facing Z → (x, y).
    Textures then tile at real scale (material scales by texture size); survives glTF export."""
    bm.normal_update()
    uv = bm.loops.layers.uv.verify()
    for f in bm.faces:
        n = f.normal; ax = max(range(3), key=lambda i: abs(n[i]))
        for l in f.loops:
            co = l.vert.co
            l[uv].uv = (co.y, co.z) if ax == 0 else (co.x, co.z) if ax == 1 else (co.x, co.y)


def _finish_obj(name, bm, coll, props):
    _world_uv(bm)
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new(name, me); coll.objects.link(ob)
    for k, v in (props or {}).items():
        ob[k] = v if isinstance(v, (int, float, str)) else json.dumps(v, ensure_ascii=False)
    return ob


def get_coll(name, parent=None):
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
        (parent.children if parent else bpy.context.scene.collection.children).link(c)
    return c


def clear_coll(c, keep=(CUTTERS,)):
    for ch in list(c.children):
        clear_coll(ch, keep)
        if ch.name not in keep: bpy.data.collections.remove(ch)
    for ob in list(c.objects):
        bpy.data.objects.remove(ob, do_unlink=True)


# ───────────────────────── materials (finish) ─────────────────────────

def hex_rgba(h, a=1.0):
    """Hex colour (sRGB, as people pick it) → linear RGBA (what Blender / glTF expect)."""
    h = h.lstrip("#")
    lin = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return tuple(lin(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4)) + (a,)


PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]


def _material(name, spec, variant=None):
    """(Re)build a Principled material. Textured materials get world-scale box mapping:
    variant 'floor' → texture spans X/Y, variant 'wall' → texture spans horizontal/Z."""
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial"); bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs[0], out.inputs[0])
    rgba = hex_rgba(spec.get("color", "#CCCCCC"), spec.get("alpha", 1.0))
    bsdf.inputs["Base Color"].default_value = rgba
    bsdf.inputs["Roughness"].default_value = spec.get("roughness", 0.6)
    bsdf.inputs["Metallic"].default_value = spec.get("metallic", 0.0)
    if rgba[3] < 1:
        bsdf.inputs["Alpha"].default_value = rgba[3]
        try: m.surface_render_method = "BLENDED"
        except AttributeError: m.blend_method = "BLEND"
    tex = spec.get("texture")
    if tex and (PROJECT_ROOT / tex).exists():
        W, H = [v / 1000 for v in spec.get("texture_size_mm", [1000, 1000])]
        tc = nt.nodes.new("ShaderNodeTexCoord"); mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (1 / W, 1 / H, 1)     # UVs are in metres (see _world_uv)
        img = nt.nodes.new("ShaderNodeTexImage")
        img.image = bpy.data.images.load(str(PROJECT_ROOT / tex), check_existing=True); img.image.reload()
        img.interpolation = "Cubic"
        nt.links.new(tc.outputs["UV"], mp.inputs["Vector"]); nt.links.new(mp.outputs[0], img.inputs["Vector"])
        nt.links.new(img.outputs["Color"], bsdf.inputs["Base Color"])
    m.diffuse_color = rgba               # Workbench / viewport solid colour
    return m


class Mats:
    """Lazy material factory: one Blender material per (finish id, variant)."""
    def __init__(self, fin):
        self.specs = fin.get("materials") or {}
        self.cache = {}
    def get(self, mid, variant=None):
        if mid not in self.specs: return None
        key = (mid, None)                # UV-mapped textures: one material for walls and floors
        if key not in self.cache:
            nm = "M_" + mid + (f"__{key[1]}" if key[1] else "")
            self.cache[key] = _material(nm, self.specs[mid], key[1])
        return self.cache[key]


def resolve(assign, keys):
    """First matching key wins: keys are ordered most specific → most general; 'x.*' wildcards supported."""
    for k in keys:                       # exact keys first
        if k in assign: return assign[k]
    for k in keys:                       # then wildcards: floor.BR1 → floor.*
        if "." in k and k.split(".")[0] + ".*" in assign: return assign[k.split(".")[0] + ".*"]
    return None


def _in_poly(x, y, ring):
    inside = False; n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]; x2, y2 = ring[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1): inside = not inside
    return inside


def room_at(x_mm, y_mm):
    for r in G["shell"]["rooms"]:
        for p in r["polygons"]:
            if _in_poly(x_mm, y_mm, p["outer"]) and not any(_in_poly(x_mm, y_mm, h) for h in p["holes"]):
                return r["id"]
    return None


def apply_materials(mats, assign, highlight=False):
    for ob in bpy.data.objects:
        kind = ob.get("kind")
        if not kind or ob.type != "MESH": continue
        if kind == "wall":
            base = [f"walls.{ob['id']}"] + (["railing"] if ob.get("type") == "railing" else []) + [f"walls.{ob.get('type')}"]
            default = mats.get(resolve(assign, base), "wall")
            slots, idx = [default], []
            for poly in ob.data.polygons:          # per face: which room does this side face?
                m = default
                if abs(poly.normal.z) < 0.5 and ob.get("type") != "railing":
                    c = poly.center + poly.normal * 0.03
                    rid = room_at(c.x * 1000, c.y * 1000)
                    if rid: m = mats.get(resolve(assign, [f"wall_faces.{rid}"] + base), "wall") or default
                if m not in slots: slots.append(m)
                idx.append(slots.index(m))
            ob.data.materials.clear()
            for m in slots:
                if m: ob.data.materials.append(m)
            for poly, i in zip(ob.data.polygons, idx): poly.material_index = i
            continue
        if kind == "floor":     keys, var = [f"floor.{ob['id']}"], "floor"
        elif kind == "ceiling": keys, var = [f"ceiling.{ob['id']}"], "floor"
        elif kind == "frame":   keys, var = [f"openings.{ob['id']}.frame", "openings.frame"], None
        elif kind == "windowsill": keys, var = [f"openings.{ob['id']}.windowsill", "openings.windowsill"], None
        elif kind == "glass":   keys, var = [f"openings.{ob['id']}.glass", "openings.glass"], None
        elif kind == "leaf":    keys, var = [f"openings.{ob['id']}.leaf", "openings.leaf"], None
        elif kind == "builtin_body":  keys, var = [f"builtin.{ob['id']}.body", "builtin.body"], None
        elif kind == "builtin_front": keys, var = [f"builtin.{ob['id']}.front", "builtin.front"], None
        elif kind == "railing_glass": keys, var = [f"railing.{ob['id']}.glass", "railing.glass", "openings.glass"], None
        elif kind == "furniture":
            m = mats.get(ob.get("material"))
            if m: ob.data.materials.clear(); ob.data.materials.append(m)
            continue
        elif kind == "builtin_top":   keys, var = [f"builtin.{ob['id']}.top", "builtin.top"], None
        elif kind == "builtin_panel": keys, var = [f"builtin.{ob['id']}.panel", "builtin.panel"], None
        elif kind == "skirting":                  # vertical faces: skirting (tile); top face: skirting.top (wall white)
            side = mats.get(resolve(assign, [f"skirting.{ob['room']}", "skirting"]), "floor")
            top = mats.get(resolve(assign, [f"skirting.{ob['room']}.top", "skirting.top"]), "floor") or side
            ob.data.materials.clear()
            for m in (side, top): ob.data.materials.append(m)
            for poly in ob.data.polygons: poly.material_index = 1 if poly.normal.z > 0.5 else 0
            continue
        elif kind == "threshold": keys, var = [f"floor.threshold.{ob['id']}", "floor.threshold", "floor.*"], None
        else: continue
        mid = resolve(assign, keys)
        if highlight and kind == "frame" and ob.get("assumed"): mid = "assumed_highlight"
        m = mats.get(mid, var)
        if m: ob.data.materials.clear(); ob.data.materials.append(m)


# ───────────────────────── layer builders ─────────────────────────

def cutters_coll():
    return get_coll(CUTTERS, get_coll(dict(LAYER_ORDER)["openings"]))


def _rail_glass_poly(nm, outer, w, coll):
    """Glass for a polygonal (L-shaped) railing: split the footprint into its rectangular parts along x."""
    xs = sorted({v[0] for v in outer}); ys = sorted({v[1] for v in outer})
    k = 0
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            cx, cy = (xs[i] + xs[i + 1]) / 2, (ys[j] + ys[j + 1]) / 2
            if not _in_poly(cx, cy, outer): continue
            x0, x1, y0, y1 = xs[i], xs[i + 1], ys[j], ys[j + 1]
            if x1 - x0 < y1 - y0: c = (x0 + x1) / 2; x0, x1 = c - 6, c + 6
            else: c = (y0 + y1) / 2; y0, y1 = c - 6, c + 6
            k += 1
            prism(f"Стекло_{nm}_{k}", [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], [], w["curb_z1"], w["z1"], coll,
                  {"kind": "railing_glass", "id": w["id"]})


def build_shell(root, data):
    cw = get_coll("Стены", root); cr = get_coll("Ограждения", root)
    cut = cutters_coll()
    cf = get_coll("Пол", root); cc = get_coll("Потолок", root)
    for w in data["walls"]:
        for k, p in enumerate(w["polygons"]):
            nm = w["id"] if len(w["polygons"]) == 1 else f"{w['id']}.{k + 1}"
            props = {"kind": "wall", "id": w["id"], "type": w["type"], "desc": w["desc"], "src": w["src"]}
            if w["type"] == "railing" and "curb_z1" in w:
                # solid curb (tile) + glass panel on top, 12 mm thick, centred on the curb
                prism(nm, p["outer"], p["holes"], w["z0"], w["curb_z1"], cr, props)
                xs = [v[0] for v in p["outer"]]; ys = [v[1] for v in p["outer"]]
                gx0, gx1, gy0, gy1 = min(xs), max(xs), min(ys), max(ys)
                if gx1 - gx0 < gy1 - gy0: c = (gx0 + gx1) / 2; gx0, gx1 = c - 6, c + 6
                else: c = (gy0 + gy1) / 2; gy0, gy1 = c - 6, c + 6
                if len(p["outer"]) <= 4:
                    prism(f"Стекло_{nm}", [[gx0, gy0], [gx1, gy0], [gx1, gy1], [gx0, gy1]], [], w["curb_z1"], w["z1"], cr,
                          {"kind": "railing_glass", "id": w["id"]})
                else:   # L-shaped railing: glass along the centre line of each straight piece
                    _rail_glass_poly(nm, p["outer"], w, cr)
                continue
            ob = prism(nm, p["outer"], p["holes"], w["z0"], w["z1"], cr if w["type"] == "railing" else cw, props)
            if w["type"] != "railing":
                md = ob.modifiers.new("Проёмы", "BOOLEAN")
                md.operation = "DIFFERENCE"; md.operand_type = "COLLECTION"; md.collection = cut
                md.solver = "EXACT"
    for r in data["rooms"]:
        for k, p in enumerate(r["polygons"]):
            plane(f"Пол_{r['id']}", p["outer"], p["holes"], r["floor_z"], cf,
                  props={"kind": "floor", "id": r["id"], "name": r["name"], "area_m2": r["area_m2"]})
            if r["ceiling_z"] is not None:
                plane(f"Потолок_{r['id']}", p["outer"], p["holes"], r["ceiling_z"], cc, flip=True,
                      props={"kind": "ceiling", "id": r["id"], "name": r["name"]})


def obox(name, o, u0, u1, v0, v1, z0, z1, coll, props):
    """Box in the opening's local frame: u along the wall from opening start, v across (from wall axis), z up."""
    sx, sy = o["start"]; dx, dy = o["dir"]; nx, ny = o["normal"]
    P = lambda u, v: [sx + u * dx + v * nx, sy + u * dy + v * ny]
    return prism(name, [P(u0, v0), P(u1, v0), P(u1, v1), P(u0, v1)], [], z0, z1, coll, props)


def build_openings(root, data):
    cut = cutters_coll(); cf = get_coll("Рамы", root); cg = get_coll("Стёкла", root)
    cl = get_coll("Полотна", root); ct = get_coll("Пороги", root)
    fw, fd = data["frame"]["width"], data["frame"]["depth"]
    LT = 40                                           # door leaf thickness, mm
    for o in data["items"]:
        base = {"id": o["id"], "template": o["template"], "desc": o["desc"], "src": o["src"],
                "assumed": ",".join(o["assumed"]), "width": o["width"], "height": o["height"], "sill": o["sill"]}
        for k, p in enumerate(o["cutter"]):
            c = prism(f"Вырез_{o['id']}", p["outer"], p["holes"], o["cutter_z0"], o["cutter_z1"], cut, {"kind": "cutter", **base})
            c.display_type = "WIRE"; c.hide_render = True; c.hide_set(True)
        w, z0, z1, t = o["width"], o["z0"], o["z1"], o["wall_thickness"]
        is_door = o["template"] != "window"
        # frame: windows/glazed doors — slim profile in the wall centre; solid doors — jamb lining over the full wall depth
        v = fd / 2 if (o["glass"] or not is_door) else t / 2 + 10
        vc = 0                                        # frame centre across the wall (left normal +)
        rv = o.get("reveal")
        if rv and (o["glass"] or not is_door):        # frame set back rv.depth from the wall face on rv.side
            vc = (1 if rv["side"] == "left" else -1) * (t / 2 - rv["depth"] - fd / 2)
        va_, vb_ = vc - v, vc + v
        pr = {"kind": "frame", **base}
        obox(f"Рама_{o['id']}_L", o, 0, fw, va_, vb_, z0, z1, cf, pr)
        obox(f"Рама_{o['id']}_R", o, w - fw, w, va_, vb_, z0, z1, cf, pr)
        obox(f"Рама_{o['id']}_T", o, fw, w - fw, va_, vb_, z1 - fw, z1, cf, pr)
        if not is_door:
            obox(f"Рама_{o['id']}_B", o, fw, w - fw, va_, vb_, z0, z0 + fw, cf, pr)
        ws = o.get("windowsill")
        if ws and rv:                                 # windowsill: fills the reveal up to the frame, sticks out of the wall
            sg = 1 if rv["side"] == "left" else -1    # by `protrude` and past both jambs by `ears`
            vf, vw, vo, e = vc + sg * fd / 2, sg * t / 2, sg * (t / 2 + ws["protrude"]), ws["ears"]
            sx, sy = o["start"]; dx, dy = o["dir"]; nx, ny = o["normal"]
            P = lambda u, vv: [sx + u * dx + vv * nx, sy + u * dy + vv * ny]
            ring = [P(0, vf), P(w, vf), P(w, vw), P(w + e, vw), P(w + e, vo), P(-e, vo), P(-e, vw), P(0, vw)]
            prism(f"Подоконник_{o['id']}", ring, [], z0 - ws["thickness"], z0, cf, {"kind": "windowsill", **base})
        if o["template"] == "door_sliding" and o["glass"]:     # mullion where two glass panels meet
            obox(f"Рама_{o['id']}_M", o, w / 2 - fw / 2, w / 2 + fw / 2, va_, vb_, z0, z1 - fw, cf, pr)
        glazed_leaf = o["template"] in ("door", "door_entrance") and o["glass"] and o.get("leaf", "open") != "none"
        sh = o.get("sash")
        if sh:                                        # sliding window: 2 sashes (profile + glass) on two tracks in the frame
            SP, SD, OV = 45, 26, 40                   # sash profile width, depth; overlap of the closed sashes at the meeting stile
            si = -1 if rv and rv["side"] == "right" else 1     # room side across the wall (reveal side), else left
            wi, za, zb = w - 2 * fw, z0 + fw, z1 - fw
            sw = (wi + OV) / 2
            a0 = fw + sh["open"] * (sw - OV)          # room-side sash (start end) slides toward the end
            for k, (u0, tv) in enumerate([(a0, vc + si * fd / 4), (w - fw - sw, vc - si * fd / 4)], 1):
                v0, v1 = tv - SD / 2, tv + SD / 2
                sp = {"kind": "leaf", **base, "sash": k}
                for nm, (b0, b1, c0, c1) in {"L": (u0, u0 + SP, za, zb), "R": (u0 + sw - SP, u0 + sw, za, zb),
                                             "B": (u0 + SP, u0 + sw - SP, za, za + SP), "T": (u0 + SP, u0 + sw - SP, zb - SP, zb)}.items():
                    obox(f"Створка_{o['id']}_{k}{nm}", o, b0, b1, v0, v1, c0, c1, cl, sp)
                obox(f"Стекло_{o['id']}_{k}", o, u0 + SP, u0 + sw - SP, tv - 4, tv + 4, za + SP, zb - SP, cg,
                     {"kind": "glass", **base})
        if o["glass"] and not glazed_leaf and not sh:
            gz0 = z0 + (fw if not is_door else 0)
            obox(f"Стекло_{o['id']}", o, fw, w - fw, vc - 5, vc + 5, gz0, z1 - fw, cg, {"kind": "glass", **base})
        lp = {"kind": "leaf", **base}
        # swing door leaf: open 90° to the swing side (as drawn on the plan) or closed in the wall plane
        if o["template"] in ("door", "door_entrance") and not o["glass"] and o.get("leaf", "open") != "none":
            lw, top = w - 2 * fw, z1 - fw
            if o["leaf"] == "closed":
                obox(f"Полотно_{o['id']}", o, fw, w - fw, -LT / 2, LT / 2, z0 + 10, top, cl, lp)
            else:
                sg = 1 if o["swing"] == "left" else -1
                u0, u1 = (fw, fw + LT) if o["hinge"] == "start" else (w - fw - LT, w - fw)
                va, vb = sorted([sg * (v + 1), sg * (v + 1 + lw)])
                obox(f"Полотно_{o['id']}", o, u0, u1, va, vb, z0 + 10, top, cl, lp)
        # glazed swing leaf (sash frame + glass), opened leaf_angle° to the swing side, pivot on the frame face
        if glazed_leaf:
            lw, top, bot = w - 2 * fw, z1 - fw, z0 + 10
            sg = 1 if o["swing"] == "left" else -1
            th = math.radians(o.get("leaf_angle", 90) if o["leaf"] == "open" else 0)
            sx, sy = o["start"]; dx, dy = o["dir"]; nx, ny = o["normal"]
            uh, e = (fw, 1) if o["hinge"] == "start" else (w - fw, -1)
            ph = (sx + uh * dx + (vc + sg * fd / 2) * nx, sy + uh * dy + (vc + sg * fd / 2) * ny)
            ax = (math.cos(th) * e * dx + math.sin(th) * sg * nx, math.cos(th) * e * dy + math.sin(th) * sg * ny)
            bx = (-math.cos(th) * sg * nx + math.sin(th) * e * dx, -math.cos(th) * sg * ny + math.sin(th) * e * dy)
            L = lambda a, b: [ph[0] + a * ax[0] + b * bx[0], ph[1] + a * ax[1] + b * bx[1]]
            box2 = lambda a0, a1, b0, b1: [L(a0, b0), L(a1, b0), L(a1, b1), L(a0, b1)]
            for nm, (a0, a1, za, zb) in {"L": (0, fw, bot, top), "R": (lw - fw, lw, bot, top),
                                         "B": (fw, lw - fw, bot, bot + fw), "T": (fw, lw - fw, top - fw, top)}.items():
                prism(f"Полотно_{o['id']}_{nm}", box2(a0, a1, 0, LT), [], za, zb, cl, lp)
            prism(f"Стекло_{o['id']}", box2(fw, lw - fw, LT / 2 - 5, LT / 2 + 5), [], bot + fw, top - fw, cg,
                  {"kind": "glass", **base})
        # barn-style sliding leaf hung on one face of the wall + header box with the rail
        sl = o.get("slide")
        if o["template"] == "door_sliding" and sl and not o["glass"]:
            ss = 1 if sl["side"] == "left" else -1
            lw = w + 60
            closed = (-30, -30 + lw)
            shift = w if sl["to"] == "end" else -w
            cur = closed if sl.get("state", "open") == "closed" else (closed[0] + shift, closed[1] + shift)
            va, vb = sorted([ss * (t / 2 + 15), ss * (t / 2 + 15 + LT)])
            obox(f"Полотно_{o['id']}", o, cur[0], cur[1], va, vb, z0 + 10, z1 + 20, cl, lp)
            ha, hb = sorted([ss * t / 2, ss * (t / 2 + 90)])
            obox(f"Короб_{o['id']}", o, min(closed[0], cur[0]), max(closed[1], cur[1]), ha, hb, z1 + 20, z1 + 140, cl, lp)
        # floor inside the opening: tile runs through without a threshold
        for k, p in enumerate(o.get("threshold") or []):
            tz, tb = p.get("z", z0), p.get("base")
            if tb is not None and tb < tz:            # higher side of a step between rooms at different levels
                prism(f"Пол_проём_{o['id']}", p["outer"], p["holes"], tb, tz, ct, {"kind": "threshold", "id": o["id"]})
            else:
                plane(f"Пол_проём_{o['id']}", p["outer"], p["holes"], tz, ct, props={"kind": "threshold", "id": o["id"]})


def _rect(x0, y0, x1, y1): return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _strip_front(r, f, t):
    """Split rect r into (body, front_strip of thickness t) on side f."""
    x0, y0, x1, y1 = r
    if f == "north": return (x0, y0, x1, y1 - t), (x0, y1 - t, x1, y1)
    if f == "south": return (x0, y0 + t, x1, y1), (x0, y0, x1, y0 + t)
    if f == "east":  return (x0, y0, x1 - t, y1), (x1 - t, y0, x1, y1)
    return (x0 + t, y0, x1, y1), (x0, y0, x0 + t, y1)


def _fronts(name, strip, f, n, z0, z1, coll, props, gap=3):
    x0, y0, x1, y1 = strip
    along_x = f in ("north", "south")
    a0, a1 = (x0, x1) if along_x else (y0, y1)
    w = (a1 - a0 - gap * (n + 1)) / n
    for i in range(n):
        s0 = a0 + gap + i * (w + gap); s1 = s0 + w
        r = (s0, y0, s1, y1) if along_x else (x0, s0, x1, s1)
        prism(f"{name}_{i + 1}", _rect(*r), [], z0 + gap, z1 - gap, coll, props)


def _slab_uv(ob, rect, f):
    """Countertop UVs: u = distance from the wall (m), v = along the wall (m) → photo spans exactly the depth."""
    x0, y0, x1, y1 = [v * S for v in rect]
    me = ob.data; uv = me.uv_layers.active
    for poly in me.polygons:
        for li in poly.loop_indices:
            co = me.vertices[me.loops[li].vertex_index].co
            u = {"east": co.x - x0, "west": x1 - co.x, "north": co.y - y0, "south": y1 - co.y}[f]
            v = co.y if f in ("east", "west") else co.x
            uv.data[li].uv = (u, v)


def build_builtin(root, data):
    T = 18                                            # front / panel thickness, mm
    for b in data:
        coll = get_coll(b.get("group", "Шкафы"), root)
        base = {"id": b["id"], "desc": b.get("desc", ""), "src": b.get("src", ""), "assumed": ",".join(b.get("assumed", []))}
        if b.get("type") == "skirting":               # strip along room walls: polygons from geometry.json
            for k, p in enumerate(b["polygons"]):
                prism(f"Плинтус_{b['room']}_{k + 1}", p["outer"], p["holes"], b["z0"], b["z1"], coll,
                      {"kind": "skirting", "room": b["room"], **base})
            continue
        r = tuple(b["rect"]); z0, z1 = b["z0"], b["z1"]; f = b["front"]; t = b.get("type", "cabinet")
        if t == "panel":                              # thin wall panel (backsplash): world UVs, image X along the wall
            prism(f"Панель_{b['id']}", _rect(*r), [], z0, z1, coll, {"kind": "builtin_panel", **base})
        elif t == "slab":
            ob = prism(f"Столешница_{b['id']}", _rect(*r), [], z0, z1, coll, {"kind": "builtin_top", **base})
            _slab_uv(ob, r, f)
        elif t == "niche":
            nz = z0 + b["niche_height"]
            along_x = f in ("north", "south")
            x0, y0, x1, y1 = r
            sides = [(x0, y0, x0 + T, y1), (x1 - T, y0, x1, y1)] if along_x else [(x0, y0, x1, y0 + T), (x0, y1 - T, x1, y1)]
            for i, sr in enumerate(sides):
                prism(f"Ниша_{b['id']}_бок{i + 1}", _rect(*sr), [], z0, z1, coll, {"kind": "builtin_body", **base})
            inner = (x0 + T, y0, x1 - T, y1) if along_x else (x0, y0 + T, x1, y1 - T)
            body, strip = _strip_front(inner, f, T)
            prism(f"Ниша_{b['id']}_шкафчик", _rect(*body), [], nz, z1, coll, {"kind": "builtin_body", **base})
            _fronts(f"Фасад_{b['id']}", strip, f, 2, nz, z1, coll, {"kind": "builtin_front", **base})
        else:                                         # cabinet / wardrobe
            pl = b.get("plinth", 0)
            body, strip = _strip_front(r, f, T)
            if pl:                                    # recessed plinth (60 mm behind the fronts)
                pb, _ = _strip_front(body, f, 60)
                prism(f"Цоколь_{b['id']}", _rect(*pb), [], z0, z0 + pl, coll, {"kind": "builtin_body", **base})
            prism(f"Корпус_{b['id']}", _rect(*body), [], z0 + pl, z1, coll, {"kind": "builtin_body", **base})
            _fronts(f"Фасад_{b['id']}", strip, f, max(1, int(b.get("doors", 2))), z0 + pl, z1, coll, {"kind": "builtin_front", **base})


def rounded_box(name, rect, z0, z1, rnd, coll, props=None):
    """Box with rounded edges. rnd = {r: radius mm, wall: east|west|north|south|none, segments: n}:
    edges lying entirely in the face against the wall stay sharp, all other edges get a circular bevel."""
    x0, y0, x1, y1 = rect
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector(((x0 if v.co.x < 0 else x1) * S, (y0 if v.co.y < 0 else y1) * S, (z0 if v.co.z < 0 else z1) * S))
    wall = rnd.get("wall", "none")
    on_wall = {"east": lambda v: abs(v.co.x - x1 * S) < 1e-6, "west": lambda v: abs(v.co.x - x0 * S) < 1e-6,
               "north": lambda v: abs(v.co.y - y1 * S) < 1e-6, "south": lambda v: abs(v.co.y - y0 * S) < 1e-6}.get(
        wall, lambda v: False)
    edges = [e for e in bm.edges if not all(on_wall(v) for v in e.verts)]
    res = bmesh.ops.bevel(bm, geom=edges, offset=float(rnd["r"]) * S, offset_type='OFFSET',
                          segments=int(rnd.get("segments", 6)), profile=0.5, affect='EDGES', clamp_overlap=True)
    for f in res["faces"]:
        f.smooth = True
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return _finish_obj(name, bm, coll, props)


def _section(ru, rv, segments, stadium):
    """Сечение цилиндра (точки (du, dv) от центра, против часовой): эллипс, вписанный в 2ru × 2rv, или
    stadium — «стадион»: полукруги радиуса min(ru, rv) на концах длинной стороны + прямые между ними."""
    if not stadium:
        return [(ru * math.cos(2 * math.pi * k / segments), rv * math.sin(2 * math.pi * k / segments))
                for k in range(segments)]
    r = min(ru, rv); h = max(ru, rv) - r; half = segments // 2
    pts = []
    for side, base in ((1, -math.pi / 2), (-1, math.pi / 2)):   # правый полукруг, затем левый
        for k in range(half + 1):
            t = base + math.pi * k / half
            pts.append((side * h + r * math.cos(t), r * math.sin(t)))
    return pts if ru >= rv else [(-dv, du) for du, dv in pts]


def cylinder(name, rect, z0, z1, axis, coll, props=None, segments=48, stadium=False):
    """Cylinder (elliptic if the box is not square across the axis) inscribed in box rect × [z0, z1].
    axis = x | y | z — direction of the cylinder axis (e.g. a round door on a west/east-facing front → x).
    stadium — вместо эллипса «стадион» (раздвинутая круглая столешница: полукруги + вставка)."""
    x0, y0, x1, y1 = rect
    lo, hi = (x0, y0, z0), (x1, y1, z1)
    a = "xyz".index(axis); u, v = [i for i in range(3) if i != a]
    c = [(lo[i] + hi[i]) / 2 for i in range(3)]; ru, rv = (hi[u] - lo[u]) / 2, (hi[v] - lo[v]) / 2
    sec = _section(ru, rv, segments, stadium); segments = len(sec)
    bm = bmesh.new()
    rings = []
    for end in (lo[a], hi[a]):
        ring = []
        for du, dv in sec:
            p = [0.0, 0.0, 0.0]
            p[a] = end; p[u] = c[u] + du; p[v] = c[v] + dv
            ring.append(bm.verts.new(tuple(q * S for q in p)))
        rings.append(ring)
    b, t_ = rings
    for k in range(segments):
        j = (k + 1) % segments
        bm.faces.new((b[k], b[j], t_[j], t_[k])).smooth = True
    bm.faces.new(b[::-1]); bm.faces.new(t_)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return _finish_obj(name, bm, coll, props)


def drape(name, rect, z0, z1, pitch, thickness, coll, props=None, seg=12):
    """Ткань со складками (шторы): волна вдоль длинной стороны rect, глубина волны = короткая сторона − thickness.
    Средняя линия: c + A·sin(2π·n·s/L), n = round(L / pitch) волн; полотно толщиной thickness — замкнутая оболочка."""
    x0, y0, x1, y1 = rect
    along_y = (y1 - y0) >= (x1 - x0)
    L = (y1 - y0) if along_y else (x1 - x0)
    lo = y0 if along_y else x0
    c = (x0 + x1) / 2 if along_y else (y0 + y1) / 2
    A = ((x1 - x0) if along_y else (y1 - y0)) / 2 - thickness / 2
    n = max(1, round(L / pitch)); N = n * seg
    P = lambda s, d, z: ((c + d, lo + s, z) if along_y else (lo + s, c + d, z))
    bm = bmesh.new(); rows = []
    for i in range(N + 1):
        s = L * i / N; m = A * math.sin(2 * math.pi * n * s / L)
        rows.append([bm.verts.new(tuple(q * S for q in P(s, m + side * thickness / 2, z)))
                     for side in (-1, 1) for z in (z0, z1)])      # [back-bottom, back-top, front-bottom, front-top]
    for a_, b_ in zip(rows, rows[1:]):
        for f in ((a_[0], b_[0], b_[1], a_[1]), (a_[2], a_[3], b_[3], b_[2]),   # две стороны полотна
                  (a_[1], b_[1], b_[3], a_[3]), (a_[0], a_[2], b_[2], b_[0])):  # верхняя и нижняя кромки
            bm.faces.new(f).smooth = True
    for r in (rows[0], rows[-1]):
        bm.faces.new((r[0], r[1], r[3], r[2]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return _finish_obj(name, bm, coll, props)


def in_default_variant(item, part):
    """Как scripts/gen/model.py:in_default_variant (тут без shapely): деталь видна в варианте по умолчанию."""
    if "when" not in part:
        return True
    opt = item.get("option") or {}
    if "choices" in opt:
        w = part["when"] if isinstance(part["when"], list) else [part["when"]]
        return opt.get("default") in w
    return bool(part["when"]) == bool(opt.get("default", False))


def follow_anchor(data, ids):
    """Восточный край (max x, мм) деталей предметов ids в вариантах по умолчанию — от него отсчитана позиция в YAML."""
    return max(p["rect"][2] for g in data if g["id"] in ids for p in g.get("parts", []) if in_default_variant(g, p))


def build_furniture(root, data, group="Мебель"):
    coll = get_coll(group, root)
    for f in data:
        follow = {"follow": ",".join(f["follow"]), "follow_anchor": follow_anchor(data, f["follow"])} if f.get("follow") else {}
        for k, part in enumerate(f.get("parts", [])):
            if part.get("drape"):
                make = lambda n, o, h, a, b, c, p, d=part["drape"]: drape(n, part["rect"], a, b, d["pitch"], d["thickness"], c, p)
            elif part.get("cylinder"):
                make = lambda n, o, h, a, b, c, p, ax=part["cylinder"], st=bool(part.get("stadium")): cylinder(
                    n, part["rect"], a, b, ax, c, p, stadium=st)
            else:
                make = (lambda n, o, h, a, b, c, p, rnd=part["round"]: rounded_box(n, part["rect"], a, b, rnd, c, p)) \
                    if part.get("round") else prism
            props = {"kind": "furniture", "id": f["id"], "part": part.get("name", ""), "material": part.get("material", ""),
                     "desc": f.get("desc", "")}
            opt = f.get("option")
            if opt and "when" in part and "choices" in opt:
                # вариант-выбор: переключатель в просмотрщике; when — id вариантов через запятую,
                # option_choices — «id=подпись» через «|» (строки: custom properties Blender → glTF extras)
                w = part["when"] if isinstance(part["when"], list) else [part["when"]]
                props.update(option=opt["id"], option_label=opt.get("label", opt["id"]), option_default=opt["default"],
                             option_choices="|".join(f"{c['id']}={c.get('label', c['id'])}" for c in opt["choices"]),
                             when=",".join(w))
            elif opt and "when" in part:   # вариант: галочка в просмотрщике (option_*), деталь видна при галочке == when
                props.update(option=opt["id"], option_label=opt.get("label", opt["id"]),
                             option_default=int(bool(opt.get("default", False))), when=int(bool(part["when"])))
            props.update(follow)           # едет по x вслед за восточным краем предметов follow (просмотрщик)
            if f.get("collide") is False:  # шторы: в режиме «Ходить» не препятствие
                props.update(soft=1)
            if part.get("slat"):           # ламель параметрической перегородки: просмотрщик пересчитывает толщину
                props.update(slat=part["slat"])
            ob = make(f"{f['id']}_{part.get('name', k + 1)}", _rect(*part["rect"]), [], part["z0"], part["z1"], coll, props)
            if not in_default_variant(f, part):
                ob.hide_render = True; ob.hide_set(True)   # не вариант по умолчанию → не в рендерах (в .glb уходит)


BUILDERS = {"shell": build_shell, "openings": build_openings, "builtin": build_builtin, "furniture": build_furniture,
            "appliances": lambda root, data: build_furniture(root, data, "Техника")}


# ───────────────────────── scene setup ─────────────────────────

def setup_scene():
    sc = bpy.context.scene
    sc.unit_settings.system = "METRIC"; sc.unit_settings.scale_length = 1.0
    sc.unit_settings.length_unit = "MILLIMETERS"


def bounds():
    xs, ys = [], []
    for w in G["shell"]["walls"]:
        for p in w["polygons"]:
            xs += [v[0] for v in p["outer"]]; ys += [v[1] for v in p["outer"]]
    return min(xs) * S, max(xs) * S, min(ys) * S, max(ys) * S


def ensure_cameras():
    """Create default cameras once (kept and never overwritten afterwards)."""
    svc = get_coll(SERVICE)
    x0, x1, y0, y1 = bounds(); cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    specs = {
        "Cam_Top":   dict(loc=(cx, cy, 30), target=(cx, cy, 0), ortho=max(x1 - x0, (y1 - y0) / 0.75) * 1.06),
        "Cam_Axo":   dict(loc=(cx - 11, cy - 13, 14), target=(cx, cy, 0.5), ortho=max(x1 - x0, y1 - y0) * 1.25),
        "Cam_Axo_NE": dict(loc=(cx + 11, cy + 13, 14), target=(cx, cy, 0.5), ortho=max(x1 - x0, y1 - y0) * 1.25),
        "Cam_WC1":   dict(loc=(6.55, -1.75, 1.55), target=(8.1, -0.3, 1.2), lens=14),
        "Cam_WC2":   dict(loc=(6.55, -4.25, 1.55), target=(8.1, -2.1, 1.1), lens=14),
        "Cam_Living": dict(loc=(3.55, -8.15, 1.6), target=(10.0, -2.8, 1.3), lens=16),
    }
    for nm, s in specs.items():
        if bpy.data.objects.get(nm): continue
        cam = bpy.data.cameras.new(nm)
        if "ortho" in s: cam.type = "ORTHO"; cam.ortho_scale = s["ortho"]
        else: cam.lens = s["lens"]
        ob = bpy.data.objects.new(nm, cam); svc.objects.link(ob)
        ob.location = s["loc"]
        d = Vector(s["target"]) - Vector(s["loc"])
        ob.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    if bpy.context.scene.camera is None:
        bpy.context.scene.camera = bpy.data.objects["Cam_Axo"]


def render(name, cam, hide=(), shadows=True):
    sc = bpy.context.scene
    sc.view_settings.view_transform = "Standard"; sc.view_settings.exposure = 0
    if sc.world is None: sc.world = bpy.data.worlds.new("World")
    sc.world.color = (0.82, 0.84, 0.87)
    sc.camera = bpy.data.objects[cam]
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "STUDIO"; sh.color_type = "TEXTURE"; sh.show_shadows = shadows; sh.show_cavity = True
    sh.cavity_type = "BOTH"; sh.show_object_outline = True
    sc.render.resolution_x, sc.render.resolution_y = 1600, 1200
    sc.render.film_transparent = False
    saved = {}
    for cn in hide:
        c = bpy.data.collections.get(cn)
        if c: saved[cn] = c.hide_render; c.hide_render = True
    sc.render.filepath = str(RENDER_DIR / f"{name}.png")
    bpy.ops.render.render(write_still=True)
    for cn, v in saved.items(): bpy.data.collections[cn].hide_render = v


def ensure_lights():
    """Soft daylight for interior renders: world ambient + one ceiling area light per indoor room (created once)."""
    svc = get_coll(SERVICE)
    w = bpy.context.scene.world or bpy.data.worlds.new("World"); bpy.context.scene.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    if bg: bg.inputs[0].default_value = (0.85, 0.88, 0.92, 1); bg.inputs[1].default_value = 0.6
    for r in G["shell"]["rooms"]:
        nm = f"Light_{r['id']}"
        if r["ceiling_z"] is None or bpy.data.objects.get(nm): continue
        xs = [v[0] for v in r["polygons"][0]["outer"]]; ys = [v[1] for v in r["polygons"][0]["outer"]]
        L = bpy.data.lights.new(nm, "AREA"); L.shape = "RECTANGLE"
        L.size = (max(xs) - min(xs)) * S * 0.7; L.size_y = (max(ys) - min(ys)) * S * 0.7
        L.energy = 30 * r["area_m2"]
        ob = bpy.data.objects.new(nm, L); svc.objects.link(ob)
        ob.location = ((min(xs) + max(xs)) / 2 * S, (min(ys) + max(ys)) / 2 * S, (r["ceiling_z"] - 20) * S)


def render_eevee(name, cam, hide=()):
    sc = bpy.context.scene
    saved = {}
    for cn in hide:
        c = bpy.data.collections.get(cn)
        if c: saved[cn] = c.hide_render; c.hide_render = True
    sc.camera = bpy.data.objects[cam]
    sc.render.engine = "BLENDER_EEVEE"
    try: sc.eevee.use_raytracing = True
    except AttributeError: pass
    sc.view_settings.view_transform = "Khronos PBR Neutral"   # цвета материалов как есть (белая краска — белая)
    sc.view_settings.exposure = -1.1
    sc.render.resolution_x, sc.render.resolution_y = 1600, 1200
    sc.render.filepath = str(RENDER_DIR / f"{name}.png")
    bpy.ops.render.render(write_still=True)
    for cn, v in saved.items(): bpy.data.collections[cn].hide_render = v


# ───────────────────────── main ─────────────────────────

if BLEND.exists():
    bpy.ops.wm.open_mainfile(filepath=str(BLEND))
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)
setup_scene()

rebuilt, cascade = [], False
for key, cname in LAYER_ORDER:
    h = f'{G["layer_hash"].get(key)}:{BUILDER_VERSION}'
    root = get_coll(cname)
    if cascade or root.get("layer_hash") != h:
        clear_coll(root)
        if key in BUILDERS and G.get(key):
            BUILDERS[key](root, G[key])
        root["layer_hash"] = h
        rebuilt.append(cname); cascade = True
bpy.data.orphans_purge(do_recursive=True)

mats = Mats(G.get("finish", {}) or {})
apply_materials(mats, (G.get("finish", {}) or {}).get("assign", {}),
                highlight=G.get("openings", {}).get("highlight_assumed", False))
ensure_cameras()
ensure_lights()

BLEND.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=str(BLEND))
print("REBUILT:", rebuilt or "nothing (all layers up to date)")
print("OBJECTS:", {c.name: len(c.all_objects) for c in bpy.context.scene.collection.children})

if RENDER_DIR:
    RENDER_DIR.mkdir(parents=True, exist_ok=True)
    render("axo", "Cam_Axo", hide=("Потолок",))
    render("axo_ne", "Cam_Axo_NE", hide=("Потолок",))
    render_eevee("top", "Cam_Top", hide=("Потолок",))
    render_eevee("living", "Cam_Living")
    render_eevee("wc1", "Cam_WC1")
    render_eevee("wc2", "Cam_WC2")
    print("RENDERS:", sorted(p.name for p in RENDER_DIR.glob("*.png")))
