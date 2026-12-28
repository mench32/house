"""Real IKEA models of the beds, table and chairs in apartment coordinates → build/web/ikea/item_<id>.glb (LOCAL files: IKEA's
meshes; the site gets them only encrypted, scripts/web/encrypt_models.mjs).

    blender --background --python scripts/blender/ikea_items.py

Sources: ikea/furniture/*.glb (git-ignored) from the IKEA product pages: BRIMNES 180×200 grey 495.900.30, HEMNES day-bed white
903.493.26, SKANSNÄS table 705.632.37 and chair 705.632.42 (brown), FAXÄLVEN mirror cabinet 60×15×95 oak effect 105.441.76. Mattresses are our own (IKEA sells them separately).
Object property when (true | false) — the state of the item's checkbox (table_open / daybed_open); no property — always shown.
Object properties door + state (closed | open) — a cabinet door, toggled by a click in the viewer.
Positions repeat the blocks of data/model/40_furniture.yaml (chairs are read from it through build/geometry.json).
"""
import json, math, pathlib
import bpy, bmesh
from mathutils import Matrix, Vector

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC, OUT = ROOT / "ikea" / "furniture", ROOT / "build" / "web" / "ikea"
G = {f["id"]: f for f in json.load(open(ROOT / "build" / "geometry.json"))["furniture"]}
mm = 0.001


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def load(name):
    """Import a model, bake the transforms: vertices in metres, x / y / z as in Blender."""
    bpy.ops.import_scene.gltf(filepath=str(SRC / f"{name}.glb")); bpy.context.view_layer.update()
    res = [o for o in bpy.data.objects if o.type == "MESH"]
    for o in res:
        w = o.matrix_world.copy(); o.parent = None; o.data.transform(w); o.matrix_world = Matrix()
    for o in [o for o in bpy.data.objects if o.type != "MESH"]: bpy.data.objects.remove(o)
    return res


def bounds(cos):
    return [min(c[i] for c in cos) / mm for i in range(3)] + [max(c[i] for c in cos) / mm for i in range(3)]


def split(ob, classify):
    """Split a mesh into objects by loose part: classify([x0, y0, z0, x1, y1, z1] mm) → group key. Returns key → object."""
    me = ob.data; key = lambda c: (round(c.x, 5), round(c.y, 5), round(c.z, 5))
    root = {}
    def find(a):
        while root.setdefault(a, a) != a: root[a] = root[root[a]]; a = root[a]
        return a
    ks = [key(v.co) for v in me.vertices]
    for e in me.edges:
        a, b = find(ks[e.vertices[0]]), find(ks[e.vertices[1]])
        if a != b: root[a] = b
    comp = {}
    for v, k in zip(me.vertices, ks): comp.setdefault(find(k), []).append(v.co)
    cls = {c: classify(bounds(cos)) for c, cos in comp.items()}
    vkey = [cls[find(k)] for k in ks]; res = {}
    for g in dict.fromkeys(cls.values()):            # порядок постоянный → одинаковый файл при каждом запуске
        o = ob.copy(); o.data = me.copy(); bpy.context.scene.collection.objects.link(o)
        bm = bmesh.new(); bm.from_mesh(o.data); bm.verts.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[v for v, k in zip(bm.verts, vkey) if k != g], context="VERTS")
        bm.to_mesh(o.data); bm.free(); res[g] = o
    bpy.data.objects.remove(ob)
    return res


def put(ob, deg, cx, cy, off=(0, 0, 0), when=None):
    """Linked copy of the object: shift off (model axes, mm), turn by deg, model centre at plan point (cx, cy) mm."""
    o = bpy.data.objects.new(ob.name + "_put", ob.data); bpy.context.scene.collection.objects.link(o)
    r = Matrix.Rotation(math.radians(deg), 4, "Z")
    o.matrix_world = Matrix.Translation((cx * mm, cy * mm, 0)) @ r @ Matrix.Translation(Vector(off) * mm)
    if when is not None: o["when"] = when
    o["_out"] = 1
    return o


def mattress(name, x0, y0, z0, x1, y1, z1, r=35):
    """Own soft box with rounded edges, model axes, mm."""
    bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1)
    for v in bm.verts:
        v.co = Vector((x0 if v.co.x < 0 else x1, y0 if v.co.y < 0 else y1, z0 if v.co.z < 0 else z1)) * mm
    bmesh.ops.bevel(bm, geom=list(bm.edges), offset=r * mm, segments=4, profile=0.5, affect="EDGES")
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
    for p in me.polygons: p.use_smooth = True
    m = bpy.data.materials.get("own_mattress") or bpy.data.materials.new("own_mattress"); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]; b.inputs["Base Color"].default_value = (0.80, 0.79, 0.76, 1); b.inputs["Roughness"].default_value = 0.95
    me.materials.append(m)
    o = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(o)
    return o


def export(item):
    bpy.context.view_layer.update(); bpy.ops.object.select_all(action="DESELECT")
    outs = [o for o in bpy.data.objects if o.get("_out")]
    for st in (None, False, True):
        cs = [o.matrix_world @ v.co for o in outs if st is None or o.get("when") in (None, st) for v in o.data.vertices]
        print("ITEM", item, "all" if st is None else st, [round(v) for v in bounds(cs)])
    for o in outs: del o["_out"]; o.select_set(True)
    OUT.mkdir(parents=True, exist_ok=True); p = OUT / f"item_{item}.glb"
    bpy.ops.export_scene.gltf(filepath=str(p), export_format="GLB", use_selection=True, export_yup=True, export_extras=True,
                              export_cameras=False, export_lights=False, export_image_format="AUTO")
    print("WEB ITEM", p.name, p.stat().st_size)


# ── BED1: BRIMNES, изголовьем к западной стене ──
reset(); (bed,) = load("brimnes180_grey")
x0, y0, x1, y1 = [G["BED1"]["parts"][1]["rect"][i] for i in range(4)]       # рама
wall = G["BED1"]["parts"][0]["rect"][0]                                     # изголовье: от стены
inner = [v.co for v in bed.data.vertices if abs(v.co.x) < .80 and -1.0 < v.co.y < .75]
base = max(c.z for c in inner) / mm
print("BRIMNES: верх опор внутри", round(base))
cx, cy = wall + 1172, (y0 + y1) / 2
put(bed, 90, cx, cy)
put(mattress("Матрас", -898, -1150, base + 15, 898, 850, base + 215, 45), 90, cx, cy)
export("BED1")

# ── DAYBED1: HEMNES, спинкой к восточной стене; разложена — передняя часть с ящиками выезжает на 790 ──
reset(); (db,) = load("hemnes_daybed_white")
SHIFT = -790; slats = []


def daybed(b):
    if b[2] > 295 and b[5] < 345 and b[3] - b[0] < 90 and b[4] - b[1] > 500:       # рейка дна: через одну едут с передней частью
        slats.append(b[0]); return ("slat", round(b[0]))
    return "move" if b[5] < 442 and b[0] > -1013 and b[3] < 1013 and b[1] < 395 else "stay"


p = split(db, daybed); order = sorted(k[1] for k in p if isinstance(k, tuple))
east = max(q["rect"][2] for q in G["DAYBED1"]["parts"]); ys = [v for q in G["DAYBED1"]["parts"] for v in q["rect"][1::2]]
cx, cy = east - 457, (min(ys) + max(ys)) / 2
for k, o in p.items():
    moves = k == "move" or (isinstance(k, tuple) and order.index(k[1]) % 2 == 1)
    if not moves: put(o, -90, cx, cy)
    else:
        put(o, -90, cx, cy, when=False); put(o, -90, cx, cy, (0, SHIFT, 0), when=True)
m = mattress("Матрас_верх", -998, -396, 338, 998, 412, 438); put(m, -90, cx, cy)
put(m, -90, cx, cy, (0, 0, 100), when=False); put(m, -90, cx, cy, (0, -808 + 18, 0), when=True)
print("HEMNES реек", len(order))
export("DAYBED1")

# ── TABLE1: SKANSNÄS; раздвигается на север: северная половина +550, между ними вставка ──
reset(); obs = load("skansnas_table_brown")
A = next(o for o in obs if bounds([v.co for v in o.data.vertices])[3] < 100); B = next(o for o in obs if o != A)
EXT = 550
pb = split(B, lambda b: "leaf" if abs(b[0] + 275) < 6 and abs(b[3] - 275) < 6 and b[5] < 720 else "half" if b[0] > -95 else "frame")
top = split(A, lambda b: "top" if b[2] > 715 and b[4] - b[1] > 1000 else "rest")
rects = [q["rect"] for q in G["TABLE1"]["parts"] if q["name"] == "Столешница"][0]
cx, cy = (rects[0] + rects[2]) / 2, (rects[1] + rects[3]) / 2
for o in top.values(): put(o, 90, cx, cy)
put(pb["half"], 90, cx, cy, when=False); put(pb["half"], 90, cx, cy, (EXT, 0, 0), when=True)
if "frame" in pb: put(pb["frame"], 90, cx, cy, when=False); put(pb["frame"], 90, cx, cy, (EXT / 2, 0, 0), when=True)
if "leaf" in pb: put(pb["leaf"], 90, cx, cy, when=False)                    # вставка сложена под столешницей
# вставка в раздвинутом столе: полоса столешницы −130…−40, растянутая вдоль волокон до 550, края выпрямлены
leaf = top["top"].copy(); leaf.data = top["top"].data.copy(); bpy.context.scene.collection.objects.link(leaf)
bm = bmesh.new(); bm.from_mesh(leaf.data)
for x, s in ((-130, -1), (-40, 1)):
    bmesh.ops.bisect_plane(bm, geom=list(bm.verts) + list(bm.edges) + list(bm.faces), plane_co=(x * mm, 0, 0), plane_no=(s, 0, 0), clear_outer=True)
for v in bm.verts:
    X = v.co.x / mm; v.co.y *= 575 / math.sqrt(575 ** 2 - X ** 2); v.co.x = (X + 130) / 90 * EXT * mm
bm.to_mesh(leaf.data); bm.free()
put(leaf, 90, cx, cy, when=True)
export("TABLE1")

# ── CHAIRS1: SKANSNÄS, по местам блоков ──
reset(); (ch,) = load("skansnas_chair_brown")
places = {}
for q in G["CHAIRS1"]["parts"]:
    n, part = q["name"].rsplit("_", 1)
    if part in ("Сиденье", "Спинка"): places.setdefault(n, {"when": q.get("when")})[part] = q["rect"]
for n, q in places.items():
    c = lambda r: Vector(((r[0] + r[2]) / 2, (r[1] + r[3]) / 2))
    back = c(q["Спинка"]) - c(q["Сиденье"]); d = (round(back.x / back.length), round(back.y / back.length))   # куда спинка
    deg = {(0, 1): 0, (0, -1): 180, (-1, 0): 90, (1, 0): -90}[d]
    s, b = q["Сиденье"], q["Спинка"]; box = [min(s[0], b[0]), min(s[1], b[1]), max(s[2], b[2]), max(s[3], b[3])]
    put(ch, deg, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, when=q["when"])
export("CHAIRS1")

# ── WC2_MIRROR, WC1_MIRROR: FAXÄLVEN над раковинами. Модель лежит на спине: x — вправо (лицом к шкафу), y — вверх, z — от стены ──
# открытая дверца — поворот на 90° наружу: зеркало у бока корпуса (±279), полотно от 106 до 384 от стены
OPEN = {"left": Matrix(((0, 0, -1, -157 * mm), (0, 1, 0, 0), (1, 0, 0, 385 * mm), (0, 0, 0, 1))),
        "right": Matrix(((0, 0, 1, 157 * mm), (0, 1, 0, 0), (-1, 0, 0, 385 * mm), (0, 0, 0, 1)))}


def hang(ob, m, **props):
    o = bpy.data.objects.new(ob.name + "_put", ob.data); bpy.context.scene.collection.objects.link(o)
    o.matrix_world = m; o["_out"] = 1
    for k, v in props.items(): o[k] = v


def faxalven(item, wall):
    """wall — сторона помещения, где висит шкаф: east (лицом на запад) | south (лицом на север). Место — по блокам предмета."""
    reset(); obs = load("faxalven60_oak")
    P = G[item]["parts"]; rs = [q["rect"] for q in P if q.get("state") is None]
    x0, y0, x1, y1 = min(r[0] for r in rs), min(r[1] for r in rs), max(r[2] for r in rs), max(r[3] for r in rs)
    zc = (min(q["z0"] for q in P) + max(q["z1"] for q in P)) / 2
    base = {"east": Matrix(((0, 0, -1, x1 * mm), (-1, 0, 0, (y0 + y1) / 2 * mm), (0, 1, 0, zc * mm), (0, 0, 0, 1))),
            "south": Matrix(((-1, 0, 0, (x0 + x1) / 2 * mm), (0, 0, 1, y0 * mm), (0, 1, 0, zc * mm), (0, 0, 0, 1)))}[wall]
    for ob in obs:
        bx = bounds([v.co for v in ob.data.vertices])
        if bx[3] - bx[0] > 500: hang(ob, base); continue                     # корпус с полками
        side = "left" if bx[0] < -200 else "right"
        p = split(ob, lambda b: "leaf" if b[2] >= 94 else "hinge")           # полотно с чашками петель | плечи петель (на корпусе)
        hang(p["hinge"], base)
        hang(p["leaf"], base, door=side, state="closed"); hang(p["leaf"], base @ OPEN[side], door=side, state="open")
    export(item)


faxalven("WC2_MIRROR", "east")
faxalven("WC1_MIRROR", "south")
