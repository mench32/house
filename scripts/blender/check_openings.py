"""Check that every opening is really cut: cast a ray through its centre across the wall; it must not hit a wall.
    blender --background build/apt205.blend --python scripts/blender/check_openings.py -- build/geometry.json
"""
import sys, json, bpy
from mathutils import Vector
G = json.load(open(sys.argv[sys.argv.index("--") + 1])); S = 0.001
dg = bpy.context.evaluated_depsgraph_get(); sc = bpy.context.scene
bad = 0
for o in G["openings"]["items"]:
    sx, sy = o["start"]; dx, dy = o["dir"]; nx, ny = o["normal"]
    for frac in (0.25, 0.5, 0.75):                         # three points along the opening
        u = o["width"] * frac; z = (o["z0"] + o["z1"]) / 2
        cx, cy = sx + u * dx, sy + u * dy
        off = o["wall_thickness"] / 2 + 100
        a = Vector(((cx - nx * off) * S, (cy - ny * off) * S, z * S)); d = Vector((nx, ny, 0))
        hit, loc, nrm, idx, ob, mtx = sc.ray_cast(dg, a, d, distance=2 * off * S)
        kind = ob.get("kind") if hit else None
        if kind == "wall":
            bad += 1; print(f"  ✗ {o['id']} at {frac}: hits wall {ob.name}")
    print(f"{o['id']:4} {o['template']:14} {o['width']:5.0f}×{o['height']:4.0f} sill {o['sill']:4.0f}: {'OK' if not bad else ''}")
print("RESULT:", "all openings cut" if bad == 0 else f"{bad} problems")
