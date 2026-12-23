"""Daylight Cycles render of the living room (local scene build/living.blend from living_scene.py).

    blender --background build/living.blend --python scripts/blender/living_render.py -- OUT.png [seconds] [width]
"""
import sys, math, pathlib
import bpy
from mathutils import Vector

out, *rest = sys.argv[sys.argv.index("--") + 1:]
seconds = int(rest[0]) if rest else 40
width = int(rest[1]) if len(rest) > 1 else 1280
sc = bpy.context.scene

pr = bpy.context.preferences.addons["cycles"].preferences
pr.compute_device_type = "METAL"; pr.get_devices()
for d in pr.devices: d.use = d.type == "METAL"          # только видеокарта: вместе с процессором выходит медленнее
sc.render.engine = "CYCLES"; sc.cycles.device = "GPU"
sc.cycles.samples = 512; sc.cycles.time_limit = seconds; sc.cycles.use_denoising = True
sc.cycles.max_bounces = 8; sc.cycles.sample_clamp_indirect = 5

for o in list(bpy.data.objects):                         # прежний служебный свет — выключить
    if o.type == "LIGHT": o.hide_render = True
for o in bpy.data.objects:                               # стёкла не должны задерживать дневной свет
    if o.type == "MESH" and any(m and ("glass" in m.name.lower() or "стек" in m.name.lower()) for m in o.data.materials):
        o.visible_shadow = False; o.visible_diffuse = False


def light(name, kind, loc, tgt, energy, color, **kw):
    L = bpy.data.lights.new(name, kind); L.energy = energy; L.color = color
    for k, v in kw.items(): setattr(L, k, v)
    ob = bpy.data.objects.new(name, L); sc.collection.objects.link(ob)
    ob.location = loc; ob.rotation_euler = (Vector(tgt) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    ob.visible_camera = False
    return ob


# небо в проёме балконной двери D8 (y −4620…−6760) + солнце с запада + мягкая подсветка из столовой
light("Day_D8", "AREA", (3.5, -5.69, 1.35), (6.5, -5.9, 1.0), 170, (0.90, 0.95, 1.0), shape="RECTANGLE", size=2.1, size_y=2.3)
light("Fill_dining", "AREA", (8.0, -6.0, 2.7), (8.0, -6.0, 0), 90, (1.0, 0.93, 0.84), shape="RECTANGLE", size=2.5, size_y=2.5)
light("Fill_living", "AREA", (4.9, -5.6, 2.75), (4.9, -6.2, 0), 45, (1.0, 0.95, 0.88), shape="RECTANGLE", size=2.5, size_y=1.8)
light("Sun", "SUN", (0, -4, 4), (3.0, -5.6, 2.3), 3.0, (1.0, 0.90, 0.76), angle=0.02)
w = sc.world; w.use_nodes = True
bg = w.node_tree.nodes["Background"]; bg.inputs[0].default_value = (0.75, 0.86, 1, 1); bg.inputs[1].default_value = 1.0

cam = bpy.data.cameras.new("Cam_Render"); co = bpy.data.objects.new("Cam_Render", cam); sc.collection.objects.link(co)
co.location = (4.05, -4.62, 1.45); cam.lens = 20
co.rotation_euler = (Vector((5.15, -7.6, 0.75)) - co.location).to_track_quat("-Z", "Y").to_euler(); sc.camera = co
sc.view_settings.view_transform = "AgX"; sc.view_settings.look = "AgX - Medium High Contrast"; sc.view_settings.exposure = -0.45
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = width, width * 5 // 8, 100
sc.render.filepath = str(pathlib.Path(out).resolve())
bpy.ops.render.render(write_still=True)
