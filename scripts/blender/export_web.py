"""Export the 3D model to glTF (.glb) for the browser viewer.

    blender --background build/apt205.blend --python scripts/blender/export_web.py -- build/web/apt205.glb

- Boolean cuts (openings) are applied in the export, cutter objects are skipped.
- Each object carries extras: layer (top collection), group (its collection), kind, id, name, area_m2 …
  → three.js puts them into object.userData (used for layer toggles and the room list).
- Cameras and lights are not exported: the viewer has its own.
"""
import sys, pathlib
import bpy

out = pathlib.Path(sys.argv[sys.argv.index("--") + 1]).resolve()
out.parent.mkdir(parents=True, exist_ok=True)

top = list(bpy.context.scene.collection.children)


def top_of(coll):
    for t in top:
        if t == coll or coll.name in {c.name for c in t.children_recursive}:
            return t.name
    return coll.name


bpy.ops.object.select_all(action="DESELECT")
n = 0
for ob in bpy.data.objects:
    if ob.type != "MESH" or ob.get("kind") in (None, "cutter"):
        continue
    c = ob.users_collection[0]
    ob["group"] = "Пол" if ob.get("kind") == "threshold" else c.name   # floor in door openings → with the floor
    ob["layer"] = top_of(c)
    ob.hide_set(False)
    ob.select_set(True)
    n += 1

bpy.ops.export_scene.gltf(
    filepath=str(out), export_format="GLB", use_selection=True,
    export_apply=True,            # apply boolean modifiers → real holes
    export_extras=True,           # custom properties → userData
    export_cameras=False, export_lights=False, export_yup=True,
    export_texcoords=True, export_normals=True,
    export_image_format="JPEG",
    export_vertex_color="ACTIVE", export_all_vertex_colors=False,   # тени в складках штор (build_3d.py: cloth)
    export_active_vertex_color_when_no_material=False,
)
print(f"WEB EXPORT: {n} objects → {out} ({out.stat().st_size / 1e6:.1f} MB)")
