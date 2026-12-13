"""Smooth sculpted hair from Sanae's own hairstyle, in Blender (headless):

    blender -b --factory-startup --python scripts/sanae3d/smooth_hair.py -- <in.vrm> <out.glb> [--voxel 0.0045] [--render dir]

Her VRoid hair is many thin anime locks. Here they're fused into one solid shape (voxel remesh: locks
closer than a few millimetres merge), smoothed like a sculpt (the lock seams melt away, the silhouette
stays hers: the side fringe, the length), thinned to a light mesh, given strand-direction UVs (v down
the hair) and the old hair's skin weights (so it follows her head and bones exactly as before). The
result is exported alone (glTF, same coordinates as the model) for hairstyles.py to put into her VRM.
--render: Cycles previews with her body for review.
"""
import argparse
import math
import sys
from pathlib import Path

import addon_utils
import bpy
from mathutils import Vector


def args():
    p = argparse.ArgumentParser()
    p.add_argument("src")
    p.add_argument("out")
    p.add_argument("--voxel", type=float, default=0.005)
    p.add_argument("--thick", type=float, default=0.007)
    p.add_argument("--grooves", type=float, default=0.0025)
    p.add_argument("--smooth", type=int, default=24)
    p.add_argument("--faces", type=int, default=14000)
    p.add_argument("--render", default="")
    return p.parse_args(sys.argv[sys.argv.index("--") + 1:])


def enable(name):
    for mod in addon_utils.modules():
        if mod.__name__.endswith("." + name) or mod.__name__ == name:
            addon_utils.enable(mod.__name__, default_set=True)
            return
    raise SystemExit(f"{name} add-on missing")


def main():
    a = args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    enable("vrm")
    bpy.ops.import_scene.vrm(filepath=a.src)
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    print("objects", [(o.name, len(o.data.vertices)) for o in meshes], flush=True)
    hair = next(o for o in meshes if "hair" in o.name.lower() and "phone" not in o.name.lower())
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    arm.data.pose_position = "REST"

    # a clean copy of the hair: shape only
    smooth = hair.copy()
    smooth.data = hair.data.copy()
    smooth.name = "SmoothHair"
    bpy.context.collection.objects.link(smooth)
    for m in list(smooth.modifiers):
        smooth.modifiers.remove(m)
    smooth.shape_key_clear() if smooth.data.shape_keys else None
    smooth.vertex_groups.clear()
    smooth.parent = None
    smooth.matrix_world = hair.matrix_world.copy()
    bpy.context.view_layer.objects.active = smooth
    for o in bpy.context.selected_objects:
        o.select_set(False)
    smooth.select_set(True)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    # the locks are paper-thin ribbons: give them real thickness first, so they fuse into a solid
    th = smooth.modifiers.new("thick", "SOLIDIFY")
    th.thickness = a.thick
    th.offset = -1.0
    bpy.ops.object.modifier_apply(modifier=th.name)
    # fuse the locks, then smooth like a sculpt (keeping the volume)
    r = smooth.modifiers.new("fuse", "REMESH")
    r.mode = "VOXEL"
    r.voxel_size = a.voxel
    r.adaptivity = 0
    bpy.ops.object.modifier_apply(modifier=r.name)
    s = smooth.modifiers.new("melt", "CORRECTIVE_SMOOTH")
    s.iterations = a.smooth
    s.factor = 0.6
    s.use_only_smooth = True
    s.smooth_type = "LENGTH_WEIGHTED"
    bpy.ops.object.modifier_apply(modifier=s.name)
    # loose crumbs off (bits of lock ends), then the ends smoothed harder than the top (no drips)
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(smooth.data)
    seen, parts = set(), []
    for v in bm.verts:
        if v.index in seen:
            continue
        stack, part = [v], []
        seen.add(v.index)
        while stack:
            x = stack.pop()
            part.append(x)
            for e in x.link_edges:
                o = e.other_vert(x)
                if o.index not in seen:
                    seen.add(o.index)
                    stack.append(o)
        parts.append(part)
    biggest = max(len(p) for p in parts)
    bmesh.ops.delete(bm, geom=[v for p in parts if len(p) < biggest * 0.02 for v in p], context="VERTS")
    bm.to_mesh(smooth.data)
    bm.free()
    zs = [v.co.z for v in smooth.data.vertices]
    top, low = max(zs), min(zs)
    ends = smooth.vertex_groups.new(name="ends")
    for v in smooth.data.vertices:
        f = min(1.0, max(0.0, (top - 0.30 - v.co.z) / 0.12))
        if f > 0:
            ends.add([v.index], f, "REPLACE")
    s2 = smooth.modifiers.new("ends", "CORRECTIVE_SMOOTH")
    s2.iterations = 40
    s2.factor = 0.8
    s2.use_only_smooth = True
    s2.vertex_group = "ends"
    bpy.ops.object.modifier_apply(modifier=s2.name)
    if "ends" in smooth.vertex_groups:
        smooth.vertex_groups.remove(smooth.vertex_groups["ends"])
    d = smooth.modifiers.new("light", "DECIMATE")
    d.ratio = min(1.0, a.faces / max(1, len(smooth.data.polygons)))
    bpy.ops.object.modifier_apply(modifier=d.name)
    bpy.ops.object.shade_smooth()
    print("smooth hair faces", len(smooth.data.polygons), flush=True)

    # UVs: around the head (u) and down the hair (v), so the strand texture runs along it
    me = smooth.data
    me.uv_layers.new(name="UVMap")
    uv = me.uv_layers.active.data
    zs = [v.co.z for v in me.vertices]
    top, bottom = max(zs), min(zs)
    centre = Vector((0, 0, top - 0.12))
    for poly in me.polygons:
        for li in poly.loop_indices:
            co = me.vertices[me.loops[li].vertex_index].co
            az = math.atan2(co.x - centre.x, co.y - centre.y)
            uv[li].uv = ((az / (2 * math.pi)) % 1.0 * 6.0, (top - co.z) / (top - bottom))

    # soft section grooves running down the hair (stripes in the UV's u, so they follow the strands)
    tex = bpy.data.textures.new("grooves", "WOOD")
    tex.wood_type = "BANDS"
    tex.noise_basis_2 = "SIN"
    tex.turbulence = 3.0
    tex.noise_scale = 0.12
    g = smooth.modifiers.new("grooves", "DISPLACE")
    g.texture = tex
    g.texture_coords = "UV"
    g.strength = a.grooves
    g.mid_level = 0.5
    bpy.ops.object.modifier_apply(modifier=g.name)
    sub = smooth.modifiers.new("soft", "CORRECTIVE_SMOOTH")
    sub.iterations = 3
    sub.use_only_smooth = True
    bpy.ops.object.modifier_apply(modifier=sub.name)

    # skin weights from her old hair (nearest surface), parented to her armature
    for vg in hair.vertex_groups:
        smooth.vertex_groups.new(name=vg.name)
    dt = smooth.modifiers.new("weights", "DATA_TRANSFER")
    dt.object = hair
    dt.use_vert_data = True
    dt.data_types_verts = {"VGROUP_WEIGHTS"}
    dt.vert_mapping = "POLYINTERP_NEAREST"
    bpy.ops.object.datalayout_transfer(modifier=dt.name)
    bpy.ops.object.modifier_apply(modifier=dt.name)
    smooth.parent = arm
    am = smooth.modifiers.new("Armature", "ARMATURE")
    am.object = arm

    mat = bpy.data.materials.new("Sanae_SmoothHair_HAIR")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.012, 0.010, 0.010, 1)
    bsdf.inputs["Roughness"].default_value = 0.42
    bsdf.inputs["Specular IOR Level"].default_value = 0.35
    me.materials.clear()
    me.materials.append(mat)

    for o in bpy.context.selected_objects:
        o.select_set(False)
    smooth.select_set(True)
    arm.select_set(True)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=a.out, use_selection=True, export_format="GLB", export_skins=True,
                              export_morph=False, export_animations=False, export_yup=True)
    print("exported", a.out, flush=True)

    if a.render:
        hair.hide_render = True
        for o in bpy.data.objects:
            if "phone" in o.name.lower():
                o.hide_render = True
        preview(smooth, Path(a.render).resolve())


def preview(hair, out: Path):
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 64
    scene.cycles.use_denoising = True
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "OPTIX"
    prefs.get_devices()
    for dev in prefs.devices:
        dev.use = dev.type == "OPTIX"
    scene.cycles.device = "GPU"
    scene.view_settings.view_transform = "AgX"
    world = bpy.data.worlds.new("w")
    scene.world = world
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.6, 0.6, 0.62, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.6
    zs = [(hair.matrix_world @ v.co).z for v in hair.data.vertices]
    top = max(zs)
    bpy.ops.object.light_add(type="AREA", location=(0.8, -1.4, top + 0.5))
    key = bpy.context.object
    key.data.size, key.data.energy = 1.2, 120
    key.rotation_euler = (Vector((0, 0, top - 0.2)) - key.location).to_track_quat("-Z", "Y").to_euler()
    out.mkdir(parents=True, exist_ok=True)
    for name, ang in (("front", 0), ("three", 40), ("back", 180)):
        cam = bpy.data.objects.new(name, bpy.data.cameras.new(name))
        bpy.context.collection.objects.link(cam)
        cam.data.lens = 70
        at = Vector((0, 0, top - 0.22))
        r = math.radians(ang)
        cam.location = at + Vector((1.1 * math.sin(r), -1.1 * math.cos(r), 0.05))
        cam.rotation_euler = (at - cam.location).to_track_quat("-Z", "Y").to_euler()
        scene.camera = cam
        scene.render.resolution_x, scene.render.resolution_y = 600, 750
        scene.render.filepath = str(out / f"hair_{name}.png")
        bpy.ops.render.render(write_still=True)
        print("rendered", name, flush=True)


main()
