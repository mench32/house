"""Build / update the 3D model in Blender from build/geometry.json.

    blender --background --python scripts/blender/build_3d.py -- build/geometry.json build/apt205.blend [RENDER_DIR]

- Opens the existing .blend if present (your own cameras/objects are kept), otherwise starts empty.
- Each layer lives in its own top-level collection with the layer hash stored on it.
  A layer is rebuilt only if its hash changed OR a lower layer was rebuilt (dependencies go bottom → top).
- Finish (materials) never rebuilds geometry: it only (re)assigns materials.
Units in geometry.json: mm. Blender scene: metres internally, displayed in mm.
"""
import sys, json, pathlib, math, random, zlib
import bpy, bmesh
from mathutils import Vector, Matrix
from mathutils.geometry import tessellate_polygon

argv = sys.argv[sys.argv.index("--") + 1:]
GEO, BLEND = pathlib.Path(argv[0]), pathlib.Path(argv[1])
RENDER_DIR = pathlib.Path(argv[2]) if len(argv) > 2 else None
G = json.loads(GEO.read_text())
S = 0.001  # mm → m
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from gen.sink import outline as sink_outline     # noqa: E402 — контур мойки (вырез и чаша)
from gen.sneaker import rings as sneaker_rings   # noqa: E402 — условный кроссовок (общая геометрия с проверками)

LAYER_ORDER = [("shell", "1 Коробка"), ("openings", "2 Проёмы"), ("builtin", "3 Встроенное"), ("furniture", "4 Мебель"),
               ("appliances", "5 Техника")]
SERVICE = "0 Служебное"
CUTTERS = "Вырезы"
BUILDER_VERSION = "77"   # bump when builder code changes → layers rebuild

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
    variant 'floor' → texture spans X/Y, variant 'wall' → texture spans horizontal/Z.
    texture_origin_mm [u, v] — world position (mm) of the image's lower-left corner on the face (a picture shown once,
    e.g. a TV screen: texture_size_mm = screen size); emission_texture: true — the picture itself glows
    (Emission Color ← image, strength emission_strength)."""
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial"); bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs[0], out.inputs[0])
    rgba = hex_rgba(spec.get("color", "#CCCCCC"), spec.get("alpha", 1.0))
    bsdf.inputs["Base Color"].default_value = rgba
    bsdf.inputs["Roughness"].default_value = spec.get("roughness", 0.6)
    bsdf.inputs["Metallic"].default_value = spec.get("metallic", 0.0)
    if spec.get("emission"):             # светящаяся деталь (лента подсветки) → glTF emissive + KHR_materials_emissive_strength
        bsdf.inputs["Emission Color"].default_value = hex_rgba(spec["emission"])
        bsdf.inputs["Emission Strength"].default_value = spec.get("emission_strength", 1.0)
    if rgba[3] < 1:
        bsdf.inputs["Alpha"].default_value = rgba[3]
        try: m.surface_render_method = "BLENDED"
        except AttributeError: m.blend_method = "BLEND"
    tex = spec.get("texture")
    if tex and (PROJECT_ROOT / tex).exists():
        W, H = [v / 1000 for v in spec.get("texture_size_mm", [1000, 1000])]
        tc = nt.nodes.new("ShaderNodeTexCoord"); mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (1 / W, 1 / H, 1)     # UVs are in metres (see _world_uv)
        if spec.get("texture_origin_mm"):                        # picture placed once: its corner at this point
            u0, v0 = [v / 1000 for v in spec["texture_origin_mm"]]
            mp.inputs["Location"].default_value = (-u0 / W, -v0 / H, 0)
        img = nt.nodes.new("ShaderNodeTexImage")
        img.image = bpy.data.images.load(str(PROJECT_ROOT / tex), check_existing=True); img.image.reload()
        img.interpolation = "Cubic"
        nt.links.new(tc.outputs["UV"], mp.inputs["Vector"]); nt.links.new(mp.outputs[0], img.inputs["Vector"])
        if spec.get("texture_origin_mm"):
            img.extension = "EXTEND"                              # no repeats past the edge
        if spec.get("emission_texture"):                          # glowing picture (TV screen switched on): the surface
            nt.links.new(img.outputs["Color"], bsdf.inputs["Emission Color"])   # stays dark glass (color), the picture glows
            bsdf.inputs["Emission Strength"].default_value = spec.get("emission_strength", 1.0)
        else:
            if spec.get("texture_tint"):                          # бесцветный рисунок × color → glTF baseColorFactor
                mx = nt.nodes.new("ShaderNodeMix"); mx.data_type = "RGBA"; mx.blend_type = "MULTIPLY"
                mx.inputs["Factor"].default_value = 1.0
                a, b = [x for x in mx.inputs if x.type == "RGBA"]; b.default_value = rgba
                nt.links.new(img.outputs["Color"], a)
                nt.links.new(next(x for x in mx.outputs if x.type == "RGBA"), bsdf.inputs["Base Color"])
            else: nt.links.new(img.outputs["Color"], bsdf.inputs["Base Color"])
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
        elif kind == "block":   keys, var = [f"blocks.{ob['id']}", f"walls.{ob['id']}"], None   # → walls.* (как стены)
        elif kind == "frame":   keys, var = [f"openings.{ob['id']}.frame", "openings.frame"], None
        elif kind == "windowsill": keys, var = [f"openings.{ob['id']}.windowsill", "openings.windowsill"], None
        elif kind == "glass":   keys, var = [f"openings.{ob['id']}.glass", "openings.glass"], None
        elif kind == "leaf":    keys, var = [f"openings.{ob['id']}.leaf", "openings.leaf"], None
        elif kind == "hardware": keys, var = [f"openings.{ob['id']}.hardware", "openings.hardware"], None
        elif kind == "builtin_sink": keys, var = [f"builtin.{ob['id']}.sink", "builtin.sink"], None
        elif kind == "builtin_body" and ob.get("gap") and resolve(assign, [f"builtin.{ob['id']}.gap"]):
            keys, var = [f"builtin.{ob['id']}.gap"], None
        elif kind == "builtin_body" and ob.get("edge") and resolve(assign, [f"builtin.{ob['id']}.edge"]):
            # carcass panel with differently coloured outside: ob["edge"] — directions of the faces that get it, or "all"
            body = mats.get(resolve(assign, [f"builtin.{ob['id']}.body", "builtin.body"]), None)
            edge = mats.get(resolve(assign, [f"builtin.{ob['id']}.edge"]), None)
            dirs = {"north": (0, 1, 0), "south": (0, -1, 0), "east": (1, 0, 0), "west": (-1, 0, 0), "up": (0, 0, 1)}
            ds = None if ob["edge"] == "all" else [Vector(dirs[e]) for e in ob["edge"].split(",")]
            ob.data.materials.clear()
            for x in (body, edge): ob.data.materials.append(x)
            for poly in ob.data.polygons: poly.material_index = 1 if ds is None or any(poly.normal.dot(d) > 0.5 for d in ds) else 0
            continue
        elif kind == "builtin_body":  keys, var = [f"builtin.{ob['id']}.body", "builtin.body"], None
        elif kind == "builtin_front": keys, var = [f"builtin.{ob['id']}.front", "builtin.front"], None
        elif kind == "builtin_plinth": keys, var = [f"builtin.{ob['id']}.plinth", "builtin.plinth",
                                                    f"builtin.{ob['id']}.body", "builtin.body"], None
        elif kind == "builtin_handle": keys, var = [f"builtin.{ob['id']}.handle", "builtin.handle"], None
        elif kind == "railing_glass": keys, var = [f"railing.{ob['id']}.glass", "railing.glass", "openings.glass"], None
        elif kind == "furniture":
            m = mats.get(ob.get("material"))
            if m: ob.data.materials.clear(); ob.data.materials.append(m)
            if m and ob.get("faces"):                 # part faces of another colour: "n=ldsp_white,u=…"
                dirs = {"n": (0, 1, 0), "s": (0, -1, 0), "e": (1, 0, 0), "w": (-1, 0, 0), "u": (0, 0, 1), "d": (0, 0, -1)}
                for i, fm in enumerate(ob["faces"].split(","), 1):
                    d, mid = fm.split("=")
                    ob.data.materials.append(mats.get(mid))
                    for poly in ob.data.polygons:
                        if poly.normal.dot(Vector(dirs[d])) > 0.5: poly.material_index = i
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
        if kind == "ceiling" and ob.get("roof"):  # roof slab: ceiling.<room> only on the underside; top and edges — roof
            rest = mats.get(resolve(assign, [f"roof.{ob['id']}", "roof", "ceiling.*"]), var)
            ob.data.materials.clear()
            for x in (m, rest): ob.data.materials.append(x)
            for poly in ob.data.polygons: poly.material_index = 0 if poly.normal.z < -0.5 else 1
            continue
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
    for rf in data.get("roofs", []):      # roof slab over a balcony (outline along the railing glass)
        for k, p in enumerate(rf["polygons"]):
            prism(f"Крыша_{rf['room']}" + (f".{k + 1}" if k else ""), p["outer"], p["holes"], rf["z0"], rf["z1"], cc,
                  {"kind": "ceiling", "id": rf["room"], "name": rf["name"], "roof": True})
    for b in data.get("blocks", []):     # beams / boxes under the ceiling: in the ceiling group, painted like the walls (no seam)
        prism(f"Балка_{b['id']}", b["points"], [], b["z0"], b["z1"], cc,
              {"kind": "block", "id": b["id"], "name": b.get("desc", b["id"]), "src": b.get("src", "")})


def obox(name, o, u0, u1, v0, v1, z0, z1, coll, props):
    """Box in the opening's local frame: u along the wall from opening start, v across (from wall axis), z up."""
    sx, sy = o["start"]; dx, dy = o["dir"]; nx, ny = o["normal"]
    P = lambda u, v: [sx + u * dx + v * nx, sy + u * dy + v * ny]
    return prism(name, [P(u0, v0), P(u1, v0), P(u1, v1), P(u0, v1)], [], z0, z1, coll, props)


def _mapped_solid(name, M, rings, coll, props):
    """Closed solid from two rings of local points (a, n, z) joined side by side; M maps a local point to plan mm + z."""
    bm = bmesh.new()
    vs = [[bm.verts.new(tuple(c * S for c in M(*p))) for p in r] for r in rings]
    b, t_ = vs; k = len(b)
    for i in range(k):
        j = (i + 1) % k
        bm.faces.new((b[i], b[j], t_[j], t_[i]))
    bm.faces.new(b[::-1]); bm.faces.new(t_)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return _finish_obj(name, bm, coll, props)


def _mbox(name, M, a0, a1, n0, n1, z0, z1, coll, props):
    q = [(a0, n0), (a1, n0), (a1, n1), (a0, n1)]
    return _mapped_solid(name, M, [[(a, n, z0) for a, n in q], [(a, n, z1) for a, n in q]], coll, props)


def _mcyl(name, M, axis, ca, cn, cz, r, l0, l1, coll, props, seg=24):
    """Round rod / disc of radius r along local axis 'n' (out of the leaf) or 'z' (vertical), from l0 to l1."""
    ring = [(r * math.cos(2 * math.pi * k / seg), r * math.sin(2 * math.pi * k / seg)) for k in range(seg)]
    if axis == "n": rings = [[(ca + x, l, cz + y) for x, y in ring] for l in (l0, l1)]
    else:           rings = [[(ca + x, cn + y, l) for x, y in ring] for l in (l0, l1)]
    ob = _mapped_solid(name, M, rings, coll, props)
    for f in ob.data.polygons: f.use_smooth = len(f.vertices) == 4
    return ob


def door_hardware(name, M, hd, a_h, faces, zf, coll, props):
    """Black door hardware on a leaf. Local frame of the leaf: a — along the leaf from the hinge edge to the latch edge,
    n — across the leaf from its middle plane, z — up (mm). a_h — handle axis; faces — [(±1, n of that face)].
    lever: L-shaped lever handle on a round rose, the arm pointing to the hinge; pull: vertical bar on two posts.
    Below the handle — a round keyhole rose."""
    zh, out = zf + hd["height"], []
    for s, nf in faces:
        f = lambda d, nf=nf, s=s: nf + s * d                    # d mm out of this leaf face
        if hd["type"] == "lever":
            out += [_mcyl(f"{name}_розетка", M, "n", a_h, 0, zh, 26, f(0), f(9), coll, props),
                    _mcyl(f"{name}_шейка", M, "n", a_h, 0, zh, 9, f(9), f(58), coll, props),
                    _mbox(f"{name}_рычаг", M, a_h - 125, a_h + 9, *sorted([f(40), f(58)]), zh - 9, zh + 9, coll, props)]
            zk = zh - 85                                          # euro-profile lock: keyhole 85 below the handle
        else:
            L = hd["length"]
            for zp in (zh - L / 2 + 15, zh + L / 2 - 15):
                out += [_mcyl(f"{name}_основание", M, "n", a_h, 0, zp, 13, f(0), f(4), coll, props),
                        _mcyl(f"{name}_стойка", M, "n", a_h, 0, zp, 8, f(4), f(50), coll, props)]
            out.append(_mcyl(f"{name}_скоба", M, "z", a_h, f(50), 0, 11, zh - L / 2, zh + L / 2, coll, props))
            zk = zh - L / 2 - 70
        out.append(_mcyl(f"{name}_скважина", M, "n", a_h, 0, zk, 21, f(0), f(8), coll, props))
    return out


def build_openings(root, data):
    cut = cutters_coll(); cf = get_coll("Рамы", root); cg = get_coll("Стёкла", root)
    cl = get_coll("Полотна", root); ct = get_coll("Пороги", root); chw = get_coll("Фурнитура", root)
    fw, fd = data["frame"]["width"], data["frame"]["depth"]
    LT = 40                                           # door leaf thickness, mm

    def st(props, key, state, default, vp=None):
        """Two-state part (viewer: click toggles `key` open ↔ closed, the part is shown in its `state`);
        vp — furniture variant props (option/when): the part is shown only in those variants."""
        return {**props, **(vp or {}), "state_key": key, "state": state, "state_default": default}

    def hide_alt(objs, state, default):
        """The state that is not the default one is not in Blender renders (it still goes to the .glb)."""
        if state != default:
            for ob in objs: ob.hide_render = True; ob.hide_set(True)

    for o in data["items"]:
        base = {"id": o["id"], "template": o["template"], "desc": o["desc"], "src": o["src"],
                "assumed": ",".join(o["assumed"]), "width": o["width"], "height": o["height"], "sill": o["sill"]}
        # click-to-toggle in the viewer: "door" — the whole opening has one state;
        # "halves" — sliding sashes: the half of the opening that was clicked picks the sash (1 — start end, 2 — end)
        sh = o.get("sash")
        movable = sh or (o["template"] in ("door", "door_entrance") and o.get("leaf", "open") != "none") \
            or (o["template"] == "door_sliding" and o.get("slide") and not o["glass"])
        if movable:
            base["toggle"] = "halves" if sh else "door"
            if sh:                                    # opening frame for the viewer: start (plan mm), direction, width
                base["uframe"] = ",".join(str(v) for v in (*o["start"], *o["dir"], o["width"]))
        for k, p in enumerate(o["cutter"]):
            c = prism(f"Вырез_{o['id']}", p["outer"], p["holes"], o["cutter_z0"], o["cutter_z1"], cut, {"kind": "cutter", **base})
            c.display_type = "WIRE"; c.hide_render = True; c.hide_set(True)
        w, z0, z1, t = o["width"], o["z0"], o["z1"], o["wall_thickness"]
        is_door = o["template"] != "window"
        # frame: windows/glazed doors — slim profile in the wall centre; solid doors — jamb lining over the full wall depth,
        # or (with reveal) a slim profile flush with the other face, like a glazed door
        rv = o.get("reveal")
        v = fd / 2 if (o["glass"] or not is_door or rv) else t / 2 + 10
        vc = 0                                        # frame centre across the wall (left normal +)
        if rv:                                        # frame set back rv.depth from the wall face on rv.side
            vc = (1 if rv["side"] == "left" else -1) * (t / 2 - rv["depth"] - fd / 2)
        va_, vb_ = vc - v, vc + v
        cs = o.get("casing")
        cs_sides = {"left": (1,), "right": (-1,), "both": (1, -1)}[cs["side"]] if cs else ()
        if cs and is_door and not rv and not o["glass"]:      # jamb lining ends flush with the wall under the casing
            if 1 in cs_sides: vb_ = t / 2
            if -1 in cs_sides: va_ = -t / 2
        pr = {"kind": "frame", **base}
        obox(f"Рама_{o['id']}_L", o, 0, fw, va_, vb_, z0, z1, cf, pr)
        obox(f"Рама_{o['id']}_R", o, w - fw, w, va_, vb_, z0, z1, cf, pr)
        obox(f"Рама_{o['id']}_T", o, fw, w - fw, va_, vb_, z1 - fw, z1, cf, pr)
        if not is_door:
            obox(f"Рама_{o['id']}_B", o, fw, w - fw, va_, vb_, z0, z0 + fw, cf, pr)
        elif o.get("frame_sill"):                     # door threshold bar: bottom frame member between the jambs
            obox(f"Рама_{o['id']}_B", o, fw, w - fw, va_, vb_, z0, z0 + o["frame_sill"], cf, pr)
        for sg in cs_sides:                           # trim on the wall face(s), over the frame: inner edge = leaf edge + gap
            tag = "_2" if sg != cs_sides[0] else ""
            vi, vo = sorted((sg * t / 2, sg * (t / 2 + cs["thickness"])))
            ua, ub, zt = fw - cs["gap"], w - fw + cs["gap"], z1 - fw + cs["gap"]
            obox(f"Наличник_{o['id']}_L{tag}", o, ua - cs["start"], ua, vi, vo, z0, zt, cf, pr)
            obox(f"Наличник_{o['id']}_R{tag}", o, ub, ub + cs["end"], vi, vo, z0, zt, cf, pr)
            obox(f"Наличник_{o['id']}_T{tag}", o, ua - cs["start"], ub + cs["end"], vi, vo, zt, zt + cs["top"], cf, pr)
        ws = o.get("windowsill")
        if ws and rv:                                 # windowsill: fills the reveal up to the frame, sticks out of the wall
            sg = 1 if rv["side"] == "left" else -1    # by `protrude` and past both jambs by `ears`
            vf, vw, vo, e = vc + sg * fd / 2, sg * t / 2, sg * (t / 2 + ws["protrude"]), ws["ears"]
            sx, sy = o["start"]; dx, dy = o["dir"]; nx, ny = o["normal"]
            P = lambda u, vv: [sx + u * dx + vv * nx, sy + u * dy + vv * ny]
            ring = [P(0, vf), P(w, vf), P(w, vw), P(w + e, vw), P(w + e, vo), P(-e, vo), P(-e, vw), P(0, vw)]
            prism(f"Подоконник_{o['id']}", ring, [], z0 - ws["thickness"], z0, cf, {"kind": "windowsill", **base})
        if o["template"] == "door_sliding" and o["glass"] and not sh:     # mullion where two fixed glass panels meet
            obox(f"Рама_{o['id']}_M", o, w / 2 - fw / 2, w / 2 + fw / 2, va_, vb_, z0, z1 - fw, cf, pr)
        glazed_leaf = o["template"] in ("door", "door_entrance") and o["glass"] and o.get("leaf", "open") != "none"
        if sh:                                        # sliding window / door: 2 sashes (profile + glass) on two tracks in the frame
            SP = 60 if is_door else 45                # sash profile width
            SD, OV = 26, 40                           # sash profile depth; overlap of the closed sashes at the meeting stile
            si = -1 if rv and rv["side"] == "right" else 1     # room side across the wall (reveal side), else left
            # sliding door: bottom track in the frame colour, sunk flush into the floor (the threshold tile has a hole
            # for it): two grooves under the sashes (sash depth + 2), lips between them; the sashes stand in the grooves
            TG, TB = 15, 20                           # groove depth, track depth below the floor
            if is_door:
                gh = SD / 2 + 1
                obox(f"Рама_{o['id']}_B", o, 0, w, va_, vb_, z0 - TB, z0 - TG, cf, pr)
                for nm, (l0, l1) in {"1": (va_, vc - fd / 4 - gh), "2": (vc - fd / 4 + gh, vc + fd / 4 - gh),
                                     "3": (vc + fd / 4 + gh, vb_)}.items():
                    obox(f"Рама_{o['id']}_B{nm}", o, 0, w, l0, l1, z0 - TG, z0, cf, pr)
            wi, za, zb = w - 2 * fw, (z0 - TG + 3 if is_door else z0 + fw), z1 - fw
            sw = (wi + OV) / 2
            # each sash: closed — over its own half; open — slid to the other end, behind / in front of the other sash
            # sash 1 (room-side track) closes the start half, sash 2 (outer track) — the end half
            spots = {1: {"closed": fw, "open": w - fw - sw}, 2: {"closed": w - fw - sw, "open": fw}}
            for k, tv in ((1, vc + si * fd / 4), (2, vc - si * fd / 4)):
                v0, v1 = tv - SD / 2, tv + SD / 2
                dflt = "open" if k == 1 and sh["open"] > 0 else "closed"
                for state, u0 in spots[k].items():
                    tag = "" if state == dflt else "_alt"
                    sp = st({"kind": "leaf", **base, "sash": k}, f"{o['id']}:{k}", state, dflt)
                    objs = [obox(f"Створка_{o['id']}_{k}{nm}{tag}", o, b0, b1, v0, v1, c0, c1, cl, sp)
                            for nm, (b0, b1, c0, c1) in {"L": (u0, u0 + SP, za, zb), "R": (u0 + sw - SP, u0 + sw, za, zb),
                                                         "B": (u0 + SP, u0 + sw - SP, za, za + SP),
                                                         "T": (u0 + SP, u0 + sw - SP, zb - SP, zb)}.items()]
                    objs.append(obox(f"Стекло_{o['id']}_{k}{tag}", o, u0 + SP, u0 + sw - SP, tv - 4, tv + 4, za + SP, zb - SP,
                                     cg, st({"kind": "glass", **base}, f"{o['id']}:{k}", state, dflt)))
                    hide_alt(objs, state, dflt)
        if o["glass"] and not glazed_leaf and not sh:
            gz0 = z0 + (fw if not is_door else 0)
            obox(f"Стекло_{o['id']}", o, fw, w - fw, vc - 5, vc + 5, gz0, z1 - fw, cg, {"kind": "glass", **base})
        lp = {"kind": "leaf", **base}
        hp = {"kind": "hardware", **base}
        hd = o.get("handle")
        sx, sy = o["start"]; dx, dy = o["dir"]; nx, ny = o["normal"]
        Wm = lambda u, vv, z: (sx + u * dx + vv * nx, sy + u * dy + vv * ny, z)    # opening frame (u, v, z) → plan
        dflt = "closed" if o.get("leaf", "open") == "closed" else "open"
        # swing door leaf: open 90° to the swing side (as drawn on the plan) or closed in the wall plane — both states
        if o["template"] in ("door", "door_entrance") and not o["glass"] and o.get("leaf", "open") != "none":
            lw, top = w - 2 * fw, z1 - fw
            sg = 1 if o["swing"] == "left" else -1
            u0, u1 = (fw, fw + LT) if o["hinge"] == "start" else (w - fw - LT, w - fw)
            va, vb = sorted([vc + sg * (v + 1), vc + sg * (v + 1 + lw)])     # open: from the frame face (vc — reveal)
            uh, e = (fw, 1) if o["hinge"] == "start" else (w - fw, -1)
            leafM = {"closed": lambda a, n, z: Wm(uh + e * a, vc + n, z),
                     "open": lambda a, n, z: Wm((u0 + u1) / 2 + n, vc + sg * (v + 1 + a), z)}
            bot = z0 + max(10, o.get("frame_sill", 0) + 5)     # над порогом рамы — зазор 5
            lv = o.get("louver")
            for state, (a0, a1, b0, b1) in {"closed": (fw, w - fw, vc - LT / 2, vc + LT / 2), "open": (u0, u1, va, vb)}.items():
                tag = "" if state == dflt else "_alt"
                if lv:                                # полотно-жалюзи: наружная сторона (ламели наружным краем вниз) —
                    # та, куда открывается дверь (swing): n 0…LT от другой стороны к ней
                    Ml = (lambda Mf: lambda a, n, z: Mf(a, sg * (n - LT / 2), z))(leafM[state])
                    objs = [louvered_mapped(f"Полотно_{o['id']}{tag}", Ml, lw, LT, bot, top, lv, cl, st(lp, o["id"], state, dflt))]
                else:
                    objs = [obox(f"Полотно_{o['id']}{tag}", o, a0, a1, b0, b1, bot, top, cl, st(lp, o["id"], state, dflt))]
                if hd:                                # handles on both faces, 60 from the latch edge
                    objs += door_hardware(f"Ручка_{o['id']}{tag}", leafM[state], hd, lw - 60, [(1, LT / 2), (-1, -LT / 2)],
                                          z0, chw, st(hp, o["id"], state, dflt))
                hide_alt(objs, state, dflt)
        # glazed swing leaf (sash frame + glass), opened leaf_angle° to the swing side or closed, pivot on the frame face
        if glazed_leaf:
            lw, top, bot = w - 2 * fw, z1 - fw, z0 + 10
            sg = 1 if o["swing"] == "left" else -1
            sx, sy = o["start"]; dx, dy = o["dir"]; nx, ny = o["normal"]
            uh, e = (fw, 1) if o["hinge"] == "start" else (w - fw, -1)
            ph = (sx + uh * dx + (vc + sg * fd / 2) * nx, sy + uh * dy + (vc + sg * fd / 2) * ny)
            # leaf_stop: in some furniture variants the open leaf hits an item → a second open position (option/when,
            # like furniture parts; the viewer shows the one that matches the switch, renders — the default variant)
            ls = o.get("leaf_stop")
            poses = [("closed", 0, None, "")]
            if ls:
                rest = [c for c, _ in ls["choices"] if c not in ls["when"]]
                poses += [("open", o.get("leaf_angle", 90), rest, ""), ("open", ls["angle"], ls["when"], "_упор")]
            else:
                poses.append(("open", o.get("leaf_angle", 90), None, ""))
            for state, deg, when, sfx in poses:
                th = math.radians(deg)
                tag = ("" if state == dflt else "_alt") + sfx
                vp = dict(option=ls["option"], option_label=ls["label"], option_default=ls["default"],
                          option_choices="|".join(f"{c}={lb}" for c, lb in ls["choices"]), when=",".join(when)) if when else None
                ax = (math.cos(th) * e * dx + math.sin(th) * sg * nx, math.cos(th) * e * dy + math.sin(th) * sg * ny)
                bx = (-math.cos(th) * sg * nx + math.sin(th) * e * dx, -math.cos(th) * sg * ny + math.sin(th) * e * dy)
                L = lambda a, b, ax=ax, bx=bx: [ph[0] + a * ax[0] + b * bx[0], ph[1] + a * ax[1] + b * bx[1]]
                box2 = lambda a0, a1, b0, b1: [L(a0, b0), L(a1, b0), L(a1, b1), L(a0, b1)]
                objs = [prism(f"Полотно_{o['id']}_{nm}{tag}", box2(a0, a1, 0, LT), [], za, zb, cl, st(lp, o["id"], state, dflt, vp))
                        for nm, (a0, a1, za, zb) in {"L": (0, fw, bot, top), "R": (lw - fw, lw, bot, top),
                                                     "B": (fw, lw - fw, bot, bot + fw), "T": (fw, lw - fw, top - fw, top)}.items()]
                # horizontal sash bars (transoms, same width as the stiles) split the glass into equal panes
                nt = o.get("transoms", 0)
                pane = (top - bot - 2 * fw - nt * fw) / (nt + 1)
                gz = [bot + fw + k * (pane + fw) for k in range(nt + 1)]
                for k, g0 in enumerate(gz[1:]):
                    objs.append(prism(f"Полотно_{o['id']}_M{k + 1}{tag}", box2(fw, lw - fw, 0, LT), [], g0 - fw, g0, cl,
                                      st(lp, o["id"], state, dflt, vp)))
                for k, g0 in enumerate(gz):
                    objs.append(prism(f"Стекло_{o['id']}{'_' + str(k + 1) if nt else ''}{tag}", box2(fw, lw - fw, LT / 2 - 5, LT / 2 + 5),
                                      [], g0, g0 + pane, cg, st({"kind": "glass", **base}, o["id"], state, dflt, vp)))
                if hd:                                # handles on the latch stile, both faces
                    gM = lambda a, n, z, L=L: (*L(a, LT / 2 + n), z)
                    objs += door_hardware(f"Ручка_{o['id']}{tag}", gM, hd, lw - fw / 2, [(1, LT / 2), (-1, -LT / 2)],
                                          z0, chw, st(hp, o["id"], state, dflt, vp))
                hide_alt(objs, state if not when or ls["default"] in when else "other variant", dflt)
        # barn-style sliding leaf hung on one face of the wall (closed / slid away) + header box with the rail over both
        sl = o.get("slide")
        if o["template"] == "door_sliding" and sl and not o["glass"]:
            ss = 1 if sl["side"] == "left" else -1
            lw = w + 60
            closed = (-30, -30 + lw)
            shift = w if sl["to"] == "end" else -w
            opened = (closed[0] + shift, closed[1] + shift)
            dflt = "closed" if sl.get("state", "open") == "closed" else "open"
            va, vb = sorted([ss * (t / 2 + 15), ss * (t / 2 + 15 + LT)])
            vm = (va + vb) / 2
            for state, (a0, a1) in {"closed": closed, "open": opened}.items():
                tag = "" if state == dflt else "_alt"
                objs = [obox(f"Полотно_{o['id']}{tag}", o, a0, a1, va, vb, z0 + 10, z1 + 20, cl, st(lp, o["id"], state, dflt))]
                if hd:                                # pull on the outer face, near the edge that leads when closing
                    ah = a0 + 70 if sl["to"] == "end" else a1 - 70
                    objs += door_hardware(f"Ручка_{o['id']}{tag}", lambda a, n, z: Wm(a, vm + ss * n, z), hd, ah,
                                          [(1, LT / 2)], z0, chw, st(hp, o["id"], state, dflt))
                hide_alt(objs, state, dflt)
            ha, hb = sorted([ss * t / 2, ss * (t / 2 + 90)])
            obox(f"Короб_{o['id']}", o, min(closed[0], opened[0]), max(closed[1], opened[1]), ha, hb, z1 + 20, z1 + 140, cl, lp)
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


def _hollow(name, body, f, z0, z1, shelves, t, coll, props, partitions=(), empty=(), bottoms=1, gap_above=False, top=True):
    """Open-front carcass behind the doors: two sides, bottom, top, back (all t thick) and `shelves` shelves
    spaced equally between bottom and top (full inner depth). partitions — along-axis centres of vertical
    partitions (full inner height and depth); shelves are cut between them. empty — indices of sections
    (from the low-coordinate end, split by partitions) left without shelves (e.g. behind a built-in oven).
    Walls (not shelves, not the back) carry edge=<front side>: finish builtin.<id>.edge colours their front edges
    and the outer faces of the two sides; gap_above — also the top face (seen through the grip gap)."""
    wall = {**props, "edge": f}
    zb = z0 + bottoms * t                             # top of the bottom panel (bottoms sheets of t, stacked upwards)
    back_side = {"north": "south", "south": "north", "east": "west", "west": "east"}[f]
    inner, back = _strip_front(body, back_side, t)
    x0, y0, x1, y1 = inner
    if f in ("north", "south"):
        sides = [(x0, y0, x0 + t, y1), (x1 - t, y0, x1, y1)]; inner = (x0 + t, y0, x1 - t, y1)
    else:
        sides = [(x0, y0, x1, y0 + t), (x0, y1 - t, x1, y1)]; inner = (x0, y0 + t, x1, y1 - t)
    prism(f"{name}_задняя", _rect(*back), [], z0, z1, coll, props)
    for i, sr in enumerate(sides):
        outer = (("west", "east") if f in ("north", "south") else ("south", "north"))[i]
        prism(f"{name}_бок{i + 1}", _rect(*sr), [], z0, z1, coll, {**wall, "edge": f"{f},{outer}"})
    for i in range(bottoms):
        prism(f"{name}_дно{i + 1 if bottoms > 1 else ''}", _rect(*inner), [], z0 + i * t, z0 + (i + 1) * t, coll, wall)
    if top:
        prism(f"{name}_верх", _rect(*inner), [], z1 - t, z1, coll, {**wall, "edge": f"{f},up"} if gap_above else wall)
    along_x = f in ("north", "south")
    x0, y0, x1, y1 = inner
    cuts = sorted(partitions)
    for k, c in enumerate(cuts):
        pr = (c - t / 2, y0, c + t / 2, y1) if along_x else (x0, c - t / 2, x1, c + t / 2)
        prism(f"{name}_перегородка{k + 1}", _rect(*pr), [], zb, z1 - t if top else z1, coll, wall)
    a0, a1 = (x0, x1) if along_x else (y0, y1)
    bounds = [a0] + [v for c in cuts for v in (c - t / 2, c + t / 2)] + [a1]
    step = (z1 - t - zb - shelves * t) / (shelves + 1)    # equal clear gaps between bottom, shelves and top
    for j in range(len(bounds) // 2):
        if j in empty:
            continue
        s0, s1 = bounds[2 * j], bounds[2 * j + 1]
        sr = (s0, y0, s1, y1) if along_x else (x0, s0, x1, s1)
        for k in range(shelves):
            sz = zb + (k + 1) * step + k * t
            suf = f"{k + 1}" if len(bounds) == 2 else f"{j + 1}_{k + 1}"
            prism(f"{name}_полка{suf}", _rect(*sr), [], sz, sz + t, coll, props)


def _drawers(name, r, f, cnt, dgap, z0, z1, face, out, coll, props, recess=None, key=None, pull=400):
    """cnt handleless drawer fronts stacked in one door section r (z0…z1 = the door's outer edges): equal heights,
    dgap mm open gaps between them to hook a hand (behind each gap a strip of the body — `recess` rect).
    Viewer: click toggles key.<k> (k = 1 from the top); open — front pulled `pull` mm out with a drawer box."""
    x0, y0, x1, y1 = r
    along_x = f in ("north", "south")
    h = (z1 - z0 - dgap * (cnt - 1)) / cnt
    bp = {k: v for k, v in props.items() if k != "kind"}
    for k in range(cnt):                              # k = 0 — top drawer
        d1 = z1 - k * (h + dgap); d0 = d1 - h
        no = k + 1
        sp = {**props, "state_key": f"{key}.{no}", "state_default": "closed", "toggle": "leaf"}
        prism(f"{name}.{no}", _rect(*r), [], d0, d1, coll, {**sp, "state": "closed"})
        sh = lambda rr, dd: (rr[0] + dd, rr[1], rr[2] + dd, rr[3]) if not along_x else (rr[0], rr[1] + dd, rr[2], rr[3] + dd)
        po = {**sp, "state": "open"}
        parts = [prism(f"{name}.{no}_откр", _rect(*sh(r, out * pull)), [], d0, d1, coll, po)]
        # drawer box behind the pulled-out front: depth = pull, walls 12, top 40 below the front top
        a0, a1 = (x0, x1) if along_x else (y0, y1)
        b0, b1 = a0 + 25, a1 - 25                     # box narrower than the front (runners)
        n_in = face + out * pull - out * (x1 - x0 if not along_x else y1 - y0)   # back face of the pulled front
        n0, n1 = sorted((n_in, n_in - out * (pull - 20)))
        bz0, bz1 = d0 + 20, d1 - 40
        W = 12
        box = [(b0, n0, b0 + W, n1), (b1 - W, n0, b1, n1), (b0, n0, b1, n0 + W) if out < 0 else (b0, n1 - W, b1, n1)]
        bpr = {**bp, "kind": "builtin_body", "state_key": f"{key}.{no}", "state_default": "closed", "toggle": "leaf", "state": "open"}
        for i, (u0, v0, u1, v1) in enumerate(box):
            rr = (u0, v0, u1, v1) if along_x else (v0, u0, v1, u1)
            parts.append(prism(f"{name}.{no}_откр_стенка{i + 1}", _rect(*rr), [], bz0, bz1, coll, bpr))
        rr = (b0, n0, b1, n1) if along_x else (n0, b0, n1, b1)
        parts.append(prism(f"{name}.{no}_откр_дно", _rect(*rr), [], bz0, bz0 + W, coll, bpr))
        for ob in parts:
            ob.hide_render = True; ob.hide_set(True)
        if k and recess is not None:                  # strip of the body behind the gap above this drawer
            prism(f"{name}_щель{k}", _rect(*recess), [], d1, d1 + dgap, coll, {**bp, "kind": "builtin_body", "edge": "all"})
            # thin floor of the gap (up to the back of the fronts) — hides the white inside of the carcass
            fl = ((x0, min(y0, recess[1]), x1, max(y1, recess[3])) if along_x else (min(x0, recess[0]), y0, max(x1, recess[2]), y1))
            fl, _ = _strip_front(fl, f, (y1 - y0) if along_x else (x1 - x0))
            prism(f"{name}_щель{k}_низ", _rect(*fl), [], d1 - 2, d1, coll, {**bp, "kind": "builtin_body", "edge": "all"})


def _fronts(name, strip, f, n, z0, z1, coll, props, gap=3, hinges=None, key=None, drawers=None, drawer_gap=30, body=None,
            widths=None):
    """n equal doors in the front strip. hinges — per door, left to right as seen standing in front of the fronts:
    left | right — hinge side, the door opens 90° outward around its outer hinge edge (viewer: click toggles
    key:<door no.>, both positions are built; the open one is not in Blender renders); none — fixed.
    drawers — per door, same order: 0 — a door; N > 0 — instead of the door N handleless drawers (see _drawers;
    for the carcass the section counts as fixed: no shelves, a partition next to an opening door)."""
    x0, y0, x1, y1 = strip
    along_x = f in ("north", "south")
    a0, a1 = (x0, x1) if along_x else (y0, y1)
    ws = [(a1 - a0 - gap * (n + 1)) * q / sum(widths or [1] * n) for q in (widths or [1] * n)]   # по порядку слева направо
    rev = f in ("north", "west")                      # viewer's left-to-right runs against the axis
    face, out = {"east": (x1, 1), "west": (x0, -1), "north": (y1, 1), "south": (y0, -1)}[f]
    t = (x1 - x0) if not along_x else (y1 - y0)       # door thickness
    rects = []
    s1 = a0
    for i in range(n):
        w = ws[n - 1 - i if rev else i]
        s0 = s1 + gap; s1 = s0 + w
        r = (s0, y0, s1, y1) if along_x else (x0, s0, x1, s1)
        no = n - i if rev else i + 1                  # door number, left to right facing the fronts
        h = hinges[no - 1] if hinges else "none"
        dn = int(drawers[no - 1]) if drawers else 0
        if dn:
            h = "none"
            rc = None
            if body is not None:                      # body behind the gaps: 20 behind the body face, as the top grip gap
                bx0, by0, bx1, by1 = _strip_front(body, f, 20)[0]
                rc = (s0, by0, s1, by1) if along_x else (bx0, s0, bx1, s1)
            _drawers(f"{name}_{no}", r, f, dn, drawer_gap, z0 + gap, z1 - gap, face, out, coll, props,
                     recess=rc, key=f"{key}:{no}")
        elif h == "none":
            prism(f"{name}_{no}", _rect(*r), [], z0 + gap, z1 - gap, coll, props)
        else:
            sp = {**props, "state_key": f"{key}:{no}", "state_default": "closed", "toggle": "leaf"}
            prism(f"{name}_{no}", _rect(*r), [], z0 + gap, z1 - gap, coll, {**sp, "state": "closed"})
            lo = (h == "left") != rev                 # hinge at the lower-coordinate edge of the door?
            c0, c1 = (s0, s0 + t) if lo else (s1 - t, s1)     # open: across — at the hinge edge, out — w from the face
            o0, o1 = sorted((face, face + out * w))
            ro = (c0, o0, c1, o1) if along_x else (o0, c0, o1, c1)
            ob = prism(f"{name}_{no}_откр", _rect(*ro), [], z0 + gap, z1 - gap, coll, {**sp, "state": "open"})
            ob.hide_render = True; ob.hide_set(True)
        lo = (h == "left") != rev
        rects.append({"rect": r, "no": no, "hinge": h, "hc": (s0 if lo else s1) if h != "none" else None,
                      "lo": lo, "s0": s0, "s1": s1, "face": face, "out": out, "key": f"{key}:{no}"})
    return rects


def _partitions(doors, gap=3, bare=()):
    """Carcass partitions from the doors (axis order): at every door hinge edge that is not at either end of the
    run (a hinge needs a panel to sit on; at the run ends that is the carcass side), and between a door that opens
    and one that does not (the fixed one closes its own section, e.g. a built-in oven). Returns (along-axis centres,
    indices of sections without shelves: only fixed doors, or doors listed in bare by number)."""
    lo_end = min(d["s0"] for d in doors); hi_end = max(d["s1"] for d in doors)
    cuts = set()
    for d in doors:
        hc = d["hc"]
        if hc is not None and abs(hc - lo_end) > 1e-6 and abs(hc - hi_end) > 1e-6:
            cuts.add(round(hc - gap / 2 if d["lo"] else hc + gap / 2, 3))
    seq = sorted(doors, key=lambda d: d["s0"])
    for d, e in zip(seq, seq[1:]):
        if (d["hinge"] == "none") != (e["hinge"] == "none"):
            cuts.add(round(d["s1"] + gap / 2, 3))
    cuts = sorted(cuts)
    bounds = [lo_end - 1] + cuts + [hi_end + 1]
    empty = []
    for j in range(len(bounds) - 1):
        sec = [d for d in seq if bounds[j] < (d["s0"] + d["s1"]) / 2 < bounds[j + 1]]
        if sec and all(d["hinge"] == "none" for d in sec) and any(e["hinge"] != "none" for e in seq):
            empty.append(j)
        elif sec and all(d["no"] in bare for d in sec):
            empty.append(j)
    return cuts, empty


def _handles(name, doors, f, sides, coll, props, w=18, out=20, edge=20, z0=1000, z1=1300):
    """Black vertical bar handles on cabinet doors, like CAB1: w × out (protrudes from the front face), z0…z1,
    `edge` mm from the door edge. sides — per door, left to right as seen standing in front of the fronts.
    doors — door info from _fronts; on a door that opens the handle also has an open position (turned 90° with
    the door around its hinge edge: sticks out on the far side from the door, as on CAB1)."""
    rev = f in ("north", "west")                      # viewer's left-to-right runs against the axis
    along_x = f in ("north", "south")
    for d in doors:
        side = sides[d["no"] - 1]
        s0, s1, face, o = d["s0"], d["s1"], d["face"], d["out"]
        lo_edge = (side == "left") != rev             # handle at the lower-coordinate edge of the door?
        a0 = s0 + edge if lo_edge else s1 - edge - w
        n0, n1 = sorted((face, face + o * out))
        hr = (a0, n0, a0 + w, n1) if along_x else (n0, a0, n1, a0 + w)
        if d["hinge"] == "none":
            prism(f"{name}_{d['no']}", _rect(*hr), [], z0, z1, coll, props)
            continue
        sp = {**props, "state_key": d["key"], "state_default": "closed", "toggle": "leaf"}
        prism(f"{name}_{d['no']}", _rect(*hr), [], z0, z1, coll, {**sp, "state": "closed"})
        hc = d["hc"]                                  # open: distance from the hinge → distance out from the face
        da0, da1 = sorted((abs(a0 - hc), abs(a0 + w - hc)))
        c0, c1 = (hc - out, hc) if d["lo"] else (hc, hc + out)
        o0, o1 = sorted((face + o * da0, face + o * da1))
        ro = (c0, o0, c1, o1) if along_x else (o0, c0, o1, c1)
        ob = prism(f"{name}_{d['no']}_откр", _rect(*ro), [], z0, z1, coll, {**sp, "state": "open"})
        ob.hide_render = True; ob.hide_set(True)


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
            cut = [sink_outline(q) for q in data if q.get("type") == "sink" and r[0] < q["rect"][0] and r[1] < q["rect"][1]
                   and r[2] > q["rect"][2] and r[3] > q["rect"][3]]
            ob = prism(f"Столешница_{b['id']}", _rect(*r), cut, z0, z1, coll, {"kind": "builtin_top", **base})
            _slab_uv(ob, r, f)
        elif t == "sink":                             # undermount bowl: wall ring + bottom + drain (cut in the slab — above)
            sp = {"kind": "builtin_sink", **base}
            inn, outr = sink_outline(b), sink_outline(b, 3)
            prism(f"Мойка_{b['id']}_стенки", outr, [inn], z0, z1, coll, sp)
            prism(f"Мойка_{b['id']}_дно", inn, [], z0, z0 + 3, coll, sp)
            cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
            cylinder(f"Мойка_{b['id']}_слив", (cx - 45, cy - 45, cx + 45, cy + 45), z0 + 3, z0 + 6, "z", coll, sp)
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
            full = r
            if b.get("end_panels"):                   # side panels up to the door faces and the countertop; the rest between them
                x0, y0, x1, y1 = r
                if f in ("north", "south"):
                    ep = [(x0, y0, x0 + T, y1), (x1 - T, y0, x1, y1)]; r = (x0 + T, y0, x1 - T, y1)
                else:
                    ep = [(x0, y0, x1, y0 + T), (x0, y1 - T, x1, y1)]; r = (x0, y0 + T, x1, y1 - T)
                for i, sr in enumerate(ep):
                    prism(f"Панель_{b['id']}_бок{i + 1}", _rect(*sr), [], z0 + pl, z1, coll, {"kind": "builtin_body", "edge": "all", **base})
            body, strip = _strip_front(r, f, T)
            if pl:                                    # recessed plinth: plinth_recess mm behind the door faces (default 18 + 60)
                pb, _ = _strip_front(full, f, b.get("plinth_recess", T + 60))
                prism(f"Цоколь_{b['id']}", _rect(*pb), [], z0, z0 + pl, coll, {"kind": "builtin_plinth", **base})
            gg = b.get("grip_gap", 0)                 # handleless: fronts stop gg below the top, body recessed there
            fd = b.get("front_drop", 0)               # handleless wall units: fronts hang fd below the body
            doors = _fronts(f"Фасад_{b['id']}", strip, f, max(1, int(b.get("doors", 2))), z0 + pl + (b.get("plinth_gap", 3) - 3 if pl else 0), z1 - gg + 3 if gg else z1, coll,
                            {"kind": "builtin_front", **base}, hinges=b.get("hinges"), key=b["id"],
                            drawers=b.get("drawers"), drawer_gap=b.get("drawer_gap", gg or 30), body=body, widths=b.get("door_widths"))
            bz1 = z1 - gg                             # body top (below the grip gap)
            if gg:
                gp = {"kind": "builtin_body", "edge": "all", "gap": 1, **base}
                gb, lip = _strip_front(body, f, 20)
                if b.get("open_top"):                 # angle profile: back wall of the gap + its floor; no block behind it
                    _, gb = _strip_front(gb, f, T)
                    prism(f"Корпус_{b['id']}_щель_низ", _rect(*lip), [], z1 - gg - 2, z1 - gg + 1, coll, gp)
                prism(f"Корпус_{b['id']}_щель", _rect(*gb), [], z1 - gg, z1, coll, gp)
            if b.get("shelves") is not None:          # hollow body: sides, bottom, top, back (T) + equal shelves inside
                cuts, empty = _partitions(doors, bare=b.get("no_shelf_doors") or ())
                _hollow(f"Корпус_{b['id']}", body, f, z0 + pl + fd, bz1, int(b["shelves"]), T, coll,
                        {"kind": "builtin_body", **base}, partitions=cuts, empty=empty,
                        bottoms=int(b.get("bottom_layers", 1)), gap_above=bool(gg),
                        top=not b.get("open_top"))
            else:
                prism(f"Корпус_{b['id']}", _rect(*body), [], z0 + pl + fd, bz1, coll, {"kind": "builtin_body", **base})
            if b.get("handles"):
                _handles(f"Ручка_{b['id']}", doors, f, b["handles"], coll, {"kind": "builtin_handle", **base})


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


def cloth(name, at, L, A, z0, z1, pitch, thickness, coll, props=None, seg=14):
    """Штора со складками вдоль линии: at(s) → (точка, нормаль) в плане, мм; A — глубина складок в каждую сторону.
    Складки как у настоящих штор на крючках: в плане — «омега» (бока крутые, волна закруглена), у ленты сверху мельче,
    книзу раскрываются; каждая чуть своя (глубина, увод внизу; случайность — от имени, сборка повторяема). Снизу подгиб 80.
    Полотно толщиной thickness — замкнутая оболочка, наружу за A не выходит. Плотная ткань (толщина > 2) затенена в глубине
    складок цветом вершин: просмотрщик такой тени сам не считает. UV в метрах: вдоль ткани × высота."""
    rnd = random.Random(zlib.crc32(name.encode()))
    n = max(1, round(L / pitch)); N = n * seg; H = z1 - z0
    dep = [rnd.uniform(0.62, 1.0) for _ in range(n + 2)]; dev = [rnd.uniform(-1, 1) for _ in range(n + 2)]
    wid = [rnd.uniform(0.72, 1.28) for _ in range(n)]; tot = sum(wid); cw = [0.0]     # складки разной ширины
    for w in wid: cw.append(cw[-1] + w * L / tot)
    base = lambda i: cw[min(n - 1, i // seg)] + (cw[min(n - 1, i // seg) + 1] - cw[min(n - 1, i // seg)]) * (i / seg - min(n - 1, i // seg))
    mix = lambda a, f: a[int(f)] + (a[int(f) + 1] - a[int(f)]) * (lambda t: t * t * (3 - 2 * t))(f - int(f))
    smooth = lambda t: (lambda q: q * q * (3 - 2 * q))(min(1.0, max(0.0, t)))
    zs = sorted({z0, z0 + 78, z0 + 82, z1 - 80, z1 - 25, z1} | {z0 + 82 + (H - 162) * k / 7 for k in range(1, 7)})
    amp = max(A - thickness / 2 - 1, 1)
    bm = bmesh.new(); grid = []; uvs = []; tone = []
    arc = [0.0]
    for zi, z in enumerate(zs):
        open_ = 0.55 + 0.45 * smooth((z1 - z) / 600)              # у ленты складки мельче
        low = smooth((z1 - z) / H)                                # увод складок нарастает книзу
        mid = []
        for i in range(N + 1):
            f = n * i / N; th = 2 * math.pi * f
            th += 0.9 * mix(dev, f) * low * math.sin(math.pi * i / N)
            sh = -0.07 * pitch * math.sin(2 * th) * open_ * min(1.0, 4 * i / N, 4 * (N - i) / N)
            mid.append((min(L, max(0.0, base(i) + sh)), amp * open_ * mix(dep, f) * math.sin(th)))
        th2 = (thickness + (1.5 if z <= z0 + 78 else 0)) / 2      # подгиб внизу — двойная ткань
        row = []
        for i, (q, m) in enumerate(mid):
            a, b = mid[max(0, i - 1)], mid[min(N, i + 1)]
            ln = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0; ns, nm = -(b[1] - a[1]) / ln, (b[0] - a[0]) / ln
            pair = []
            for side in (-1, 1):
                (px, py), (nx, ny) = at(min(L, max(0.0, q + ns * side * th2))); d = m + nm * side * th2
                e = 0.5 + 0.5 * side * m / amp                # 1 — гребень складки с этой стороны, 0 — глубина
                tone.append(0.56 + 0.44 * smooth(e * 1.15))
                pair.append(bm.verts.new(((px + nx * d) * S, (py + ny * d) * S, z * S)))
            row.append(pair)
        if zi == len(zs) // 2:
            for a, b in zip(mid, mid[1:]): arc.append(arc[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        grid.append(row)
    for z in zs:
        for i in range(N + 1): uvs += [(arc[i] * S, z * S)] * 2
    for r0, r1 in zip(grid, grid[1:]):
        for i in range(N):
            bm.faces.new((r0[i][0], r0[i + 1][0], r1[i + 1][0], r1[i][0])).smooth = True
            bm.faces.new((r0[i][1], r1[i][1], r1[i + 1][1], r0[i + 1][1])).smooth = True
        for i in (0, N):
            bm.faces.new((r0[i][0], r1[i][0], r1[i][1], r0[i][1]))
    for r in (grid[0], grid[-1]):
        for i in range(N): bm.faces.new((r[i][0], r[i][1], r[i + 1][1], r[i + 1][0]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    ob = _finish_obj(name, bm, coll, props)
    uv = ob.data.uv_layers.active.data
    for l in ob.data.loops: uv[l.index].uv = uvs[l.vertex_index]
    if thickness > 2:
        ca = ob.data.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
        for v, t in zip(ca.data, tone): v.color = (t, t, t, 1)
    return ob


def drape(name, rect, z0, z1, pitch, thickness, coll, props=None):
    """Ткань со складками (шторы) вдоль длинной стороны rect; глубина складок = короткая сторона. Геометрия — cloth."""
    x0, y0, x1, y1 = rect
    if (y1 - y0) >= (x1 - x0):
        c = (x0 + x1) / 2; return cloth(name, lambda s: ((c, y0 + s), (1, 0)), y1 - y0, (x1 - x0) / 2, z0, z1, pitch, thickness, coll, props)
    c = (y0 + y1) / 2; return cloth(name, lambda s: ((x0 + s, c), (0, 1)), x1 - x0, (y1 - y0) / 2, z0, z1, pitch, thickness, coll, props)


def drape_path(name, pts, width, z0, z1, pitch, thickness, coll, props=None):
    """Ткань со складками вдоль линии pts (path_pts из model.py, углы уже скруглены); нормаль на дугах плавная."""
    cum = [0.0]
    for a, b in zip(pts, pts[1:]):
        cum.append(cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    dirs = [((b[0] - a[0]) / ((c1 - c0) or 1), (b[1] - a[1]) / ((c1 - c0) or 1)) for a, b, c0, c1 in zip(pts, pts[1:], cum, cum[1:])]
    vd = [dirs[0]] + [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(dirs, dirs[1:])] + [dirs[-1]]   # в вершинах — среднее
    def at(s):                                     # точка и единичная нормаль на длине s
        i = next((k for k in range(1, len(cum)) if cum[k] >= s), len(cum) - 1)
        a, b = pts[i - 1], pts[i]; ln = cum[i] - cum[i - 1] or 1.0; t = (s - cum[i - 1]) / ln
        if ln < 60: d = [vd[i - 1][k] + (vd[i][k] - vd[i - 1][k]) * t for k in (0, 1)]                      # короткий кусок дуги
        else: d = dirs[i - 1]
        l = math.hypot(*d) or 1.0
        return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t), (-d[1] / l, d[0] / l)
    return cloth(name, at, cum[-1], width / 2, z0, z1, pitch, thickness, coll, props)


def louvered(name, rect, z0, z1, lv, coll, props=None):
    """Дверца-жалюзи одним объектом: rect — габарит полотна (тонкая сторона — толщина), lv = {face: e|w|n|s — куда
    смотрит наружная сторона, stile — ширина боковых брусков, rail — высота верхнего/нижнего, pitch — шаг ламелей,
    blade — ширина ламели (хорда), angle — наклон ламели от горизонтали, °, thickness — толщина ламели (3)}.
    Ламели идут от бруска до бруска, наружный край ниже внутреннего (снаружи внутрь не видно)."""
    x0, y0, x1, y1 = rect
    f = lv["face"]
    T = (x1 - x0) if f in ("e", "w") else (y1 - y0)            # толщина полотна
    L = (y1 - y0) if f in ("e", "w") else (x1 - x0)            # ширина полотна
    def M(a, n, z):                                            # a — вдоль ширины, n — от внутренней стороны к наружной
        return {"e": (x0 + n, y0 + a), "w": (x1 - n, y0 + a), "n": (x0 + a, y0 + n), "s": (x0 + a, y1 - n)}[f] + (z,)
    return louvered_mapped(name, M, L, T, z0, z1, lv, coll, props)


def louvered_mapped(name, M, L, T, z0, z1, lv, coll, props=None):
    """Полотно-жалюзи в своих координатах: a — вдоль ширины 0…L, n — по толщине 0…T от внутренней стороны к наружной,
    z — высота; M(a, n, z) → точка плана (мм). Так строятся и дверцы мебели (louvered), и полотна дверей в проёмах
    (закрытое в стене и открытое — повёрнутое вокруг петель)."""
    bm = bmesh.new()
    def hexa(pts):                                             # 8 точек (a, n, z): низ 4, верх 4 — по кругу
        vs = [bm.verts.new(tuple(c * S for c in M(*p))) for p in pts]
        for q in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
            bm.faces.new([vs[i] for i in q])
    def box(a0, a1, n0, n1, za, zb):
        hexa([(a0, n0, za), (a1, n0, za), (a1, n1, za), (a0, n1, za), (a0, n0, zb), (a1, n0, zb), (a1, n1, zb), (a0, n1, zb)])
    st, rl = lv["stile"], lv["rail"]
    box(0, st, 0, T, z0, z1); box(L - st, L, 0, T, z0, z1)       # боковые бруски
    box(st, L - st, 0, T, z0, z0 + rl); box(st, L - st, 0, T, z1 - rl, z1)   # нижний и верхний
    th = math.radians(lv["angle"]); c, tb = lv["blade"], lv.get("thickness", 3)
    u = (math.cos(th), -math.sin(th))                          # вдоль хорды: наружу и вниз (n, z)
    w = (math.sin(th), math.cos(th))                           # по толщине ламели
    za, zb = z0 + rl, z1 - rl
    k = max(1, int((zb - za) // lv["pitch"]))
    for i in range(k):
        zc = za + (zb - za) * (i + 0.5) / k
        sec = [(T / 2 + su * c / 2 * u[0] + sw * tb / 2 * w[0], zc + su * c / 2 * u[1] + sw * tb / 2 * w[1])
               for su, sw in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        hexa([(st, n, z) for n, z in sec] + [(L - st, n, z) for n, z in sec])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return _finish_obj(name, bm, coll, props)


def option_defaults():
    """Как scripts/gen/model.py:option_defaults: id переключателя → его значение по умолчанию (мебель + техника)."""
    items = (G.get("furniture") or []) + (G.get("appliances") or [])
    res = {f["option"]["id"]: (f["option"]["default"] if "choices" in f["option"] else bool(f["option"].get("default", False)))
           for f in items if isinstance(f.get("option"), dict)}
    for f in items:                                     # несколько переключателей у предмета (options)
        for o in f.get("options") or []:
            res[o["id"]] = o["default"]
    return res


def need_ok(need, values):
    """Как scripts/gen/model.py:need_ok: условие need {id переключателя: вариант | [варианты] | true|false} выполнено."""
    for oid, w in (need or {}).items():
        v = values.get(oid)
        if isinstance(w, bool):
            if bool(v) != w: return False
        elif v not in ([w] if isinstance(w, str) else w):
            return False
    return True


def in_default_variant(item, part, defaults=None):
    """Как scripts/gen/model.py:in_default_variant (тут без shapely): деталь видна в варианте по умолчанию."""
    if part.get("state") == "open":                     # дверца: по умолчанию закрыта
        return False
    if defaults is not None and not need_ok(part.get("need"), defaults):   # условие на другие переключатели
        return False
    if "when" not in part:
        return True
    opt = item.get("option") or {}
    if "choices" in opt:
        w = part["when"] if isinstance(part["when"], list) else [part["when"]]
        return opt.get("default") in w
    return bool(part["when"]) == bool(opt.get("default", False))


def follow_anchor(data, ids, defaults=None):
    """Восточный край (max x, мм) деталей предметов ids в вариантах по умолчанию — от него отсчитана позиция в YAML."""
    return max(p["rect"][2] for g in data if g["id"] in ids for p in g.get("parts", []) if in_default_variant(g, p, defaults))


def profiled(name, rect, pts, coll, props=None, axis="x"):
    """Side-profile solid: polygon pts [[y, z], …] (mm, plan y and height) extruded along x from rect x0 to x1
    (plastic brackets of a shoe-cabinet fitting and the like). axis y: pts [[x, z], …] extruded along y from y0 to y1
    (wall-rail brackets on a west / east wall)."""
    M = lambda a, n, z: (a, n, z)
    if axis == "y":
        return _mapped_solid(name, M, [[(x, rect[1], z) for x, z in pts], [(x, rect[3], z) for x, z in pts]], coll, props)
    return _mapped_solid(name, M, [[(rect[0], y, z) for y, z in pts], [(rect[2], y, z) for y, z in pts]], coll, props)


def chamfered(name, rect, z0, z1, ch, coll, props=None):
    """Board with one corner cut off by a size × size triangle through its thickness (a finger pull on a door).
    ch: {x|y: min|max — which end along the board's width, z: min|max — bottom / top, size}; the thickness is the other
    plan axis."""
    ax = "x" if "x" in ch else "y"
    a0, a1, n0, n1 = (rect[0], rect[2], rect[1], rect[3]) if ax == "x" else (rect[1], rect[3], rect[0], rect[2])
    ca = a0 if ch[ax] == "min" else a1
    cz = z0 if ch["z"] == "min" else z1
    s = ch["size"]; da = s if ca == a0 else -s; dz = s if cz == z0 else -s
    poly = []
    for a, z in [(a0, z0), (a1, z0), (a1, z1), (a0, z1)]:
        if (a, z) == (ca, cz):                        # the corner → two points of the cut
            poly += [(a, z + dz), (a + da, z)] if (a == a0) == (z == z0) else [(a + da, z), (a, z + dz)]
        else:
            poly.append((a, z))
    M = (lambda a, n, z: (a, n, z)) if ax == "x" else (lambda a, n, z: (n, a, z))
    return _mapped_solid(name, M, [[(a, n0, z) for a, z in poly], [(a, n1, z) for a, z in poly]], coll, props)


def grain_uv(ob, rect, z0, z1, g):
    """Wood grain along axis g (x|y|z) of the part: the texture's grain runs along the image height (v), so v = g.
    Faces across the grain (end faces / edge banding) — grain along the longer side of that face, like a real edge band."""
    ext = {"x": rect[2] - rect[0], "y": rect[3] - rect[1], "z": z1 - z0}
    me = ob.data; uv = me.uv_layers.active
    for poly in me.polygons:
        n = poly.normal; ax = "xyz"[max(range(3), key=lambda i: abs(n[i]))]
        rest = [a for a in "xyz" if a != ax]
        v = g if g != ax else max(rest, key=lambda a: ext[a])
        u = next(a for a in rest if a != v)
        for li in poly.loop_indices:
            co = me.vertices[me.loops[li].vertex_index].co
            uv.data[li].uv = (getattr(co, u), getattr(co, v))
    ob["grain"] = g


TILT_DIRS = {"n": (0, 1), "s": (0, -1), "e": (1, 0), "w": (-1, 0)}


def tilt(ob, rect, z0, tl):
    """Tilt a part: its top leans toward tl['to'] (n|s|e|w) by tl['angle']°; pivot — the centre of the part's rect in plan
    at height tl['z'] (default: the part's bottom z0). Axis = z × d, so the up vector turns toward d (Rodrigues).
    tl['at'] — the axis position in plan instead of the rect centre (y for to n|s, x for e|w): parts of one hinged unit
    (a tilt-out door with its bin) share at and z and turn about the same axis."""
    dx, dy = TILT_DIRS[tl["to"]]
    cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    if "at" in tl:
        cx, cy = (cx, tl["at"]) if dx == 0 else (tl["at"], cy)
    p = Vector((cx * S, cy * S, tl.get("z", z0) * S))
    R = Matrix.Rotation(math.radians(tl["angle"]), 4, Vector((-dy, dx, 0)))
    ob.data.transform(Matrix.Translation(p) @ R @ Matrix.Translation(-p))
    ob["tilt"] = json.dumps(tl)


def sneaker(name, rect, sh, coll, props=None):
    """Условный кроссовок (поле детали sneaker, scripts/gen/sneaker.py): лофт сечений от носка к пятке, торцы закрыты,
    бока сглажены. x — по центру rect."""
    rs = sneaker_rings(sh, (rect[0] + rect[2]) / 2)
    bm = bmesh.new()
    vs = [[bm.verts.new(tuple(c * S for c in p)) for p in r] for r in rs]
    k = len(vs[0])
    for a, b in zip(vs, vs[1:]):
        for i in range(k):
            j = (i + 1) % k
            bm.faces.new((a[i], a[j], b[j], b[i]))
    for r in (vs[0][::-1], vs[-1]):
        bm.faces.new(r)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    ob = _finish_obj(name, bm, coll, props)
    for f in ob.data.polygons: f.use_smooth = len(f.vertices) == 4
    return ob


def build_furniture(root, data, group="Мебель"):
    coll = get_coll(group, root)
    defaults = option_defaults()
    for f in data:
        follow = {"follow": ",".join(f["follow"]), "follow_anchor": follow_anchor(data, f["follow"], defaults)} if f.get("follow") else {}
        for k, part in enumerate(f.get("parts", [])):
            if part.get("path_pts") and part.get("drape"):     # ткань по линии (шторы с загибом)
                make = lambda n, o, h, a, b, c, p, d=part["drape"], pp=part["path_pts"], w=part["path"]["width"]: \
                    drape_path(n, pp, w, a, b, d["pitch"], d["thickness"], c, p)
            elif part.get("path_pts"):                        # профиль по линии (карниз с угловыми деталями)
                make = lambda n, o, h, a, b, c, p, ol=part["outline"]: prism(n, ol, [], a, b, c, p)
            elif part.get("drape"):
                make = lambda n, o, h, a, b, c, p, d=part["drape"]: drape(n, part["rect"], a, b, d["pitch"], d["thickness"], c, p)
            elif part.get("louver"):
                make = lambda n, o, h, a, b, c, p, lv=part["louver"]: louvered(n, part["rect"], a, b, lv, c, p)
            elif part.get("sneaker"):                         # условный кроссовок (лофт, scripts/gen/sneaker.py)
                make = lambda n, o, h, a, b, c, p, sh=part["sneaker"]: sneaker(n, part["rect"], sh, c, p)
            elif part.get("profile"):                         # контур сбоку, вытянутый по x (кронштейны фурнитуры)
                make = lambda n, o, h, a, b, c, p, pf=part["profile"], ax=part.get("profile_axis", "x"): \
                    profiled(n, part["rect"], pf, c, p, ax)
            elif part.get("chamfer"):                         # доска со срезанным углом (дверца без ручки)
                make = lambda n, o, h, a, b, c, p, ch=part["chamfer"]: chamfered(n, part["rect"], a, b, ch, c, p)
            elif part.get("cylinder"):
                make = lambda n, o, h, a, b, c, p, ax=part["cylinder"], st=bool(part.get("stadium")): cylinder(
                    n, part["rect"], a, b, ax, c, p, stadium=st)
            else:
                make = (lambda n, o, h, a, b, c, p, rnd=part["round"]: rounded_box(n, part["rect"], a, b, rnd, c, p)) \
                    if part.get("round") else prism
            props = {"kind": "furniture", "id": f["id"], "part": part.get("name", ""), "material": part.get("material", ""),
                     "desc": f.get("desc", "")}
            if part.get("faces"):          # грани другого цвета: «n=материал,…» (красит apply_materials)
                props.update(faces=",".join(f"{d}={m}" for d, m in part["faces"].items()))
            opt = f.get("option")
            if opt and "when" in part and "choices" in opt:
                # вариант-выбор: переключатель в просмотрщике; when — id вариантов через запятую,
                # option_choices — «id=подпись» через «|» (строки: custom properties Blender → glTF extras)
                w = part["when"] if isinstance(part["when"], list) else [part["when"]]
                props.update(option=opt["id"], option_label=opt.get("label", opt["id"]), option_default=opt["default"],
                             option_choices="|".join(f"{c['id']}={c.get('label', c['id'])}" for c in opt["choices"]),
                             when=",".join(w))
                if part.get("click"):      # клик по детали: «текущий>следующий» через запятую (шторы)
                    props.update(click=",".join(f"{k}>{v}" for k, v in part["click"].items()))
            elif opt and "when" in part:   # вариант: галочка в просмотрщике (option_*), деталь видна при галочке == when
                props.update(option=opt["id"], option_label=opt.get("label", opt["id"]),
                             option_default=int(bool(opt.get("default", False))), when=int(bool(part["when"])))
            if opt and opt.get("click") is False:   # клик по предмету не переключает его галочку (только дверцы)
                props.update(noclick=1)
            if opt and "choices" not in opt and part.get("click") is True:   # клик по этой детали — галочка (выключатель)
                props.update(click_option=opt["id"])
            if part.get("need"):           # условие на другие переключатели: «id=вариант,вариант;id=1» (галочка: 1 | 0)
                props.update(need=";".join(f"{k}=" + (str(int(w)) if isinstance(w, bool) else ",".join([w] if isinstance(w, str) else w))
                                           for k, w in part["need"].items()))
                # свои переключатели предмета (options), от которых зависит деталь: описание для просмотрщика —
                # «id~подпись~по умолчанию~id=подпись|id=подпись» через «;»
                own = [o for o in f.get("options") or [] if o["id"] in part["need"]]
                if own:
                    props.update(options_meta=";".join(
                        "~".join((o["id"], o.get("label", o["id"]), o["default"],
                                  "|".join(f"{c['id']}={c.get('label', c['id'])}" for c in o["choices"]))) for o in own))
            for o in f.get("options") or []:   # переключатель цвета: «id~подпись~по умолчанию~id=подпись|…~id=#цвет|…[~flat]»
                if o.get("recolor") and o["recolor"] == part.get("material"):
                    props.update(recolor="~".join((o["id"], o.get("label", o["id"]), o["default"],
                                                   "|".join(f"{c['id']}={c.get('label', c['id'])}" for c in o["choices"]),
                                                   "|".join(f"{c['id']}={c['color']}" for c in o["choices"] if c.get("color")))
                                                  + (("flat",) if o.get("flat") else ())))
            if part.get("light"):          # светящаяся деталь: лента (down / up — свет по её длине) или светильник (point)
                props.update(light_dir=part["light"])
            if part.get("door"):           # дверца: клик в просмотрщике открывает / закрывает (ключ «CAB1:right»)
                props.update(state_key=f"{f['id']}:{part['door']}", state=part["state"], state_default="closed", toggle="leaf")
            props.update(follow)           # едет по x вслед за восточным краем предметов follow (просмотрщик)
            if f.get("collide") is False:  # шторы: в режиме «Ходить» не препятствие
                props.update(soft=1)
            if part.get("slat"):           # ламель параметрической перегородки: просмотрщик пересчитывает толщину
                props.update(slat=part["slat"])
            ob = make(f"{f['id']}_{part.get('name', k + 1)}", _rect(*part["rect"]), [], part["z0"], part["z1"], coll, props)
            if part.get("grain"):          # волокна дерева вдоль оси детали (до наклона: UV поворачиваются вместе с ней)
                grain_uv(ob, part["rect"], part["z0"], part["z1"], part["grain"])
            if part.get("tilt"):           # наклон: поворот вокруг горизонтальной оси через центр низа детали
                tilt(ob, part["rect"], part["z0"], part["tilt"])
            if not in_default_variant(f, part, defaults):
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


# Камеры внутри (рендер EEVEE): render-имя → камера. Квартира — по умолчанию;
# другая модель задаёт свои в 00_project.yaml → views: {имя: {loc: [x, y, z], target: [x, y, z], lens}} (мм).
DEFAULT_VIEWS = {
    "living": ("Cam_Living", dict(loc=(3.55, -8.15, 1.6), target=(10.0, -2.8, 1.3), lens=16)),
    "wc1":    ("Cam_WC1",    dict(loc=(6.55, -1.75, 1.55), target=(8.1, -0.3, 1.2), lens=14)),
    "wc2":    ("Cam_WC2",    dict(loc=(6.55, -4.25, 1.55), target=(8.1, -2.1, 1.1), lens=14)),
}


def interior_views():
    if not G.get("views"):
        return DEFAULT_VIEWS
    return {k: ("Cam_" + k, dict(loc=tuple(c * S for c in v["loc"]), target=tuple(c * S for c in v["target"]),
                                 lens=v.get("lens", 16)))
            for k, v in G["views"].items()}


def ensure_cameras():
    """Create default cameras once (kept and never overwritten afterwards)."""
    svc = get_coll(SERVICE)
    x0, x1, y0, y1 = bounds(); cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    d = max(x1 - x0, y1 - y0)
    k = min(1.0, d / 5)                          # маленькая модель (кладовка) — камера аксонометрии ближе; квартира — как было
    # у маленькой модели высота (~2.5 м) больше плана → в кадр по высоте, центр кадра на середине высоты
    ortho, tz = (d * 1.25, 0.5) if k == 1 else (max(d, 2.6) * 1.45, 1.1)
    specs = {
        "Cam_Top":   dict(loc=(cx, cy, 30), target=(cx, cy, 0), ortho=max(x1 - x0, (y1 - y0) / 0.75) * 1.06),
        "Cam_Axo":   dict(loc=(cx - 11 * k, cy - 13 * k, 14 * k), target=(cx, cy, tz), ortho=ortho),
        "Cam_Axo_NE": dict(loc=(cx + 11 * k, cy + 13 * k, 14 * k), target=(cx, cy, tz), ortho=ortho),
        **{cam: spec for cam, spec in interior_views().values()},
    }
    from_yaml = {cam for cam, _ in interior_views().values()} if G.get("views") else set()
    for nm, s in specs.items():
        ob = bpy.data.objects.get(nm)
        if ob and nm not in from_yaml: continue      # камеры из views (00_project.yaml) — по YAML при каждой сборке
        if ob is None:
            cam = bpy.data.cameras.new(nm)
            ob = bpy.data.objects.new(nm, cam); svc.objects.link(ob)
        cam = ob.data
        if "ortho" in s: cam.type = "ORTHO"; cam.ortho_scale = s["ortho"]
        else: cam.lens = s["lens"]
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
    for name, (cam, _) in interior_views().items():
        render_eevee(name, cam)
    print("RENDERS:", sorted(p.name for p in RENDER_DIR.glob("*.png")))
