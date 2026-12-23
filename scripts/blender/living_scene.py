"""Local living-room scene with the real IKEA sofa meshes (not for the public site: the meshes are IKEA's).

    blender --background build/apt205.blend --python scripts/blender/living_scene.py -- up1 build/living.blend [OUT_DIR]

- Switches SOFA1 / SLATS1 to the given variant and moves the table and chairs (follow) like the browser viewer does.
- Hides the sofa blocks and puts the modules from ikea/uppakra/*.glb (git-ignored) in their place.
- Writes a separate .blend; build/apt205.blend is only read. The meshes carry no "kind" → export_web.py skips them anyway.
"""
import sys, math, pathlib
import bpy
from mathutils import Vector

variant, out, *rest = sys.argv[sys.argv.index("--") + 1:]
OUT_DIR = pathlib.Path(rest[0]).resolve() if rest else None
variant, slats, color = (variant.split(":") + ["", ""])[:3]   # «up7» — с перегородкой под него; «up7:none» — без неё;
slats = slats or variant                                       # «up7:none:dark_grey» — другой чехол (ikea/uppakra/<цвет>/)
out = pathlib.Path(out).resolve()
MESHES = pathlib.Path(__file__).resolve().parents[2] / "ikea" / "uppakra"
S = 0.001

# Габариты рамы модуля в его осях, мм (спереди −y, спинка +y, «слева» −x) — сняты с моделей, по ним стыкуем модули.
FRAME = {"seat15_arm_left": (-623, -486, 624, 543), "seat15_arm_right": (-624, -486, 624, 544),
         "chaise_arm_left": (-629, -874, 632, 897),
         "corner": (-540, -479, 487, 553), "seat15": (-552, -488, 551, 545)}
# Модель шезлонга у IKEA на 2–3 % крупнее остальных (сиденье 354 вместо 343, спинка 795 вместо 776, ширина 1285 вместо 1250
# по паспорту) → масштаб (ширина, глубина, высота) до паспортных 1250 × 1800 и вровень с соседним модулем.
SCALE = {"chaise_arm_left": (0.977, 0.99, 0.977)}
FRAME = {n: tuple(v * SCALE.get(n, (1, 1, 1))[i % 2] for i, v in enumerate(f)) for n, f in FRAME.items()}
LEG_H = 125          # ножка 129, на 4 утоплена в раму
# Вариант → модули: (файл, поворот°, [x, y] — юго-западный угол рамы в плане, мм). 20 от стен — плинтус.
X0, Y0 = 3270, -8240
SOFAS = {
    "up1": [("corner", 90, (X0, Y0)),                               # у балкона: спинки на запад и юг
            ("seat15", 180, (X0 + 1032, Y0)),                       # вдоль южной стены
            ("corner", 180, (X0 + 1032 + 1103, Y0)),                # у перегородки: спинки на юг и восток
            ("seat15_arm_left", -90, (X0 + 1032 + 1103 + 1027 - 1029, Y0 + 1032))],   # на север, подлокотник на конце
    "up2": [("corner", 90, (X0, Y0)),                               # прямой: закрытый конец у балкона
            ("seat15", 180, (X0 + 1032, Y0)),
            ("seat15_arm_left", 180, (X0 + 1032 + 1103, Y0))],      # подлокотник у стола
    "up6": [("seat15_arm_right", 180, (X0, Y0)),                    # прямой: подлокотник у балкона
            ("seat15", 180, (X0 + 1248, Y0)),
            ("corner", 180, (X0 + 1248 + 1103, Y0))],               # закрытый конец у стола
    "up3": [("seat15_arm_right", 180, (X0, Y0)),                    # подлокотник у балкона
            ("seat15", 180, (X0 + 1248, Y0)),
            ("corner", 180, (X0 + 1248 + 1103, Y0)),
            ("seat15_arm_left", -90, (X0 + 1248 + 1103 + 1027 - 1029, Y0 + 1032))],
    "up4": [("seat15_arm_right", 180, (X0, Y0)),                    # прямой из двух: подлокотники с обеих сторон
            ("seat15_arm_left", 180, (X0 + 1248, Y0))],
    "up5": [("seat15_arm_right", 180, (X0, Y0)),                    # у стола — шезлонг
            ("chaise_arm_left", 180, (X0 + 1248, Y0))],
    "up7": [("corner", 90, (X0, Y0)),                               # как up2, у стола — шезлонг
            ("seat15", 180, (X0 + 1032, Y0)),
            ("chaise_arm_left", 180, (X0 + 1032 + 1103, Y0))],
}
CURTAIN_SHIFT = {"up1": 90, "up2": 90, "up3": 90, "up4": 90, "up5": 90, "up6": 90, "up7": 90}      # собранные шторы — севернее, чтобы не входили в угол дивана (мм)


def rotated(frame, deg):
    c, s = round(math.cos(math.radians(deg))), round(math.sin(math.radians(deg)))
    pts = [(x * c - y * s, x * s + y * c) for x in frame[::2] for y in frame[1::2]]
    return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)


def show(ob, on):
    ob.hide_render = not on; ob.hide_set(not on)


# ── вариант дивана и перегородки, стол следом ──
parts = [o for o in bpy.data.objects if o.get("id") in ("SOFA1", "SLATS1")]
for o in parts:
    if o.get("when") is not None:
        show(o, (variant if o["id"] == "SOFA1" else slats) in str(o["when"]).split(","))
bpy.context.view_layer.update()
on = [o for o in parts if not o.hide_render]
if not {o["id"] for o in on} >= {"SOFA1"}:
    sys.exit(f"нет варианта {variant}")
edge = max((o.matrix_world @ Vector(c)).x for o in on for c in o.bound_box)
for o in bpy.data.objects:
    if o.get("follow"):
        o.location.x += edge - o["follow_anchor"] * S
    if str(o.get("id", "")) == "CURTAIN1" and not o.hide_render and "карниз" not in str(o.get("part", "")).lower():
        o["_curtain"] = 1

# ── модули IKEA ──
coll = bpy.data.collections.new("IKEA UPPÅKRA (локально)")
bpy.context.scene.collection.children.link(coll)


def load(name):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(MESHES / (color if name != "leg" else "") / f"{name}.glb"))
    ob = next(o for o in bpy.data.objects if o not in before and o.type == "MESH")
    bpy.context.view_layer.update()
    ob.data.transform(ob.matrix_world); ob.parent = None; ob.matrix_world.identity()
    for o in [o for o in bpy.data.objects if o not in before and o != ob]:
        bpy.data.objects.remove(o)
    for c in list(ob.users_collection): c.objects.unlink(ob)
    return ob


src = {n: load(n) for n in {m[0] for m in SOFAS[variant]} | {"leg"}}
legs = []
for k, (name, deg, (x, y)) in enumerate(SOFAS[variant], 1):
    r = rotated(FRAME[name], deg)
    ob = bpy.data.objects.new(f"UPPAKRA_{k}_{name}", src[name].data); coll.objects.link(ob)
    dx, dy = x - r[0], y - r[1]
    ob.scale = SCALE.get(name, (1, 1, 1)); ob.rotation_euler = (0, 0, math.radians(deg)); ob.location = (dx * S, dy * S, LEG_H * S)
    print("MODULE", k, name, [round(v) for v in (r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy)])
    for lx in (r[0] + dx + 65, r[2] + dx - 65):
        for ly in (r[1] + dy + 65, r[3] + dy - 65):
            if all(math.hypot(lx - a, ly - b) > 200 for a, b in legs):     # на стыке — одна ножка на два модуля
                legs.append((lx, ly))
for k, (x, y) in enumerate(legs, 1):
    ob = bpy.data.objects.new(f"UPPAKRA_leg_{k}", src["leg"].data); coll.objects.link(ob)
    ob.location = (x * S, y * S, 0)
for o in src.values(): bpy.data.objects.remove(o)
for o in on:
    if o["id"] == "SOFA1": show(o, False)
for o in bpy.data.objects:
    if o.get("_curtain"): o.location.y += CURTAIN_SHIFT.get(variant, 0) * S

bpy.context.view_layer.update()
pts = [o.matrix_world @ Vector(c) for o in coll.objects for c in o.bound_box]
print("SOFA BBOX mm", [round(min(p[i] for p in pts) * 1000) for i in range(3)], [round(max(p[i] for p in pts) * 1000) for i in range(3)], "legs", len(legs))
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(out), copy=True)
print("SAVED", out)

# ── диван отдельным файлом для ЛОКАЛЬНОГО просмотрщика (build/ не в git; rebuild.sh копирует в docs/ только свой список) ──
web = out.parent / "web" / "ikea" / f"sofa_{variant}.glb"
web.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.object.select_all(action="DESELECT")
if color:      # другой чехол: просмотрщику нужна только ткань — один модуль вместо всего дивана
    web = web.with_name(f"fabric_{color}.glb")
for o in coll.objects: o.select_set(not color or "seat15" in o.name)
bpy.ops.export_scene.gltf(filepath=str(web), export_format="GLB", use_selection=True, export_yup=True,
                          export_cameras=False, export_lights=False, export_image_format="AUTO")
print("WEB SOFA", web, web.stat().st_size)

# ── быстрые проверочные кадры ──
if OUT_DIR:
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"; sc.eevee.taa_render_samples = 24     # только проверка посадки; красивый рендер — отдельно
    sc.view_settings.view_transform = "AgX"; sc.view_settings.exposure = 0.3
    sc.render.resolution_x, sc.render.resolution_y = 960, 600
    cam = bpy.data.cameras.new("check"); co = bpy.data.objects.new("check", cam); sc.collection.objects.link(co); sc.camera = co
    ceil = bpy.data.collections.get("Потолок")
    for nm, loc, tgt, lens, top in (("check_main", (3.6, -4.75, 1.55), (5.5, -7.5, .55), 20, 0), ("check_top", (4.95, -6.6, 12), (4.95, -6.601, 0), 0, 1),
                                    ("check_arm", (5.0, -4.7, 1.2), (6.0, -6.6, .5), 28, 0)):
        co.location = loc; co.rotation_euler = (Vector(tgt) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        cam.type = "ORTHO" if top else "PERSP"
        if top: cam.ortho_scale = 6.4
        else: cam.lens = lens
        if ceil: ceil.hide_render = bool(top)
        sc.render.filepath = str(OUT_DIR / f"{nm}.png"); bpy.ops.render.render(write_still=True)
