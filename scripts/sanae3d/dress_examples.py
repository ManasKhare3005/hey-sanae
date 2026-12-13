r"""Outfit ideas for Sanae, rendered in Blender (headless) so a direction can be picked before the real
outfits are built into her model:

    blender -b --factory-startup --python scripts/sanae3d/dress_examples.py -- <in.vrm> <hair.glb> <out dir>

Each look is fitted to her own body: the bodice and sleeves are cut from her body surface (by bone
weights, neckline and sleeve length) and puffed out a little; skirts are built ring by ring from her
waist down, sized from her hips and legs at each height, then flared, gathered or pleated. Arms are
posed down. One picture per look + the same camera for all.
"""
import math
import sys
from pathlib import Path

import addon_utils
import bmesh
import bpy
from mathutils import Matrix, Quaternion, Vector

TORSO = ("Hips", "Spine", "Chest", "UpperChest", "Neck", "Shoulder", "Bust")
ARM = ("UpperArm", "LowerArm")

LOOKS = [
    {"name": "sundress", "label": "Summer sundress", "neck": ("square", 0.075), "straps": True, "sleeve": None,
     "hem": 0.50, "flare": 0.30, "folds": ("gather", 0.010, 14),
     "colour": (0.95, 0.80, 0.33), "pattern": ("dots", (1, 1, 1), 70)},
    {"name": "sweater_dress", "label": "Cosy sweater dress", "neck": ("high", 0.0), "sleeve": 0.98,
     "hem": 0.66, "flare": 0.06, "folds": ("gather", 0.003, 10), "puff": 0.010,
     "colour": (0.78, 0.68, 0.56), "pattern": ("knit", None, 0)},
    {"name": "black_dress", "label": "Little black dress", "neck": ("v", 0.09), "sleeve": None,
     "hem": 0.68, "flare": 0.42, "folds": ("gather", 0.008, 9),
     "colour": (0.025, 0.022, 0.03), "pattern": ("satin", None, 0)},
    {"name": "plaid_skirt", "label": "Blouse + plaid skirt", "neck": ("scoop", 0.035), "sleeve": 0.22,
     "hem": 0.62, "flare": 0.35, "folds": ("pleat", 0.012, 22), "top_colour": (0.93, 0.93, 0.9),
     "colour": (0.55, 0.08, 0.1), "pattern": ("plaid", (0.08, 0.08, 0.12), 0)},
    {"name": "maxi_dress", "label": "Flowy maxi dress", "neck": ("v", 0.06), "sleeve": 0.12, "puff": 0.02,
     "hem": 0.12, "flare": 0.38, "folds": ("gather", 0.016, 11),
     "colour": (0.42, 0.55, 0.75), "pattern": ("dots", (0.95, 0.9, 0.85), 55)},
]


def enable(name):
    for mod in addon_utils.modules():
        if mod.__name__.endswith("." + name):
            addon_utils.enable(mod.__name__, default_set=True)
            return
    raise SystemExit(f"{name} add-on missing")


def bone_z(arm, key):
    b = next(b for b in arm.data.bones if b.name.endswith(key) and "_C_" in b.name)
    return (arm.matrix_world @ b.head_local).z


def weight_sum(v, groups, keys):
    s = 0.0
    for g in v.groups:
        name = groups[g.group].name
        if any(k in name for k in keys):
            s += g.weight
    return s


class Fig:
    def __init__(self, body, arm):
        self.body, self.arm = body, arm
        self.hips = bone_z(arm, "Hips")
        self.spine = bone_z(arm, "Spine")
        self.chest = bone_z(arm, "Chest")
        self.upper = bone_z(arm, "UpperChest")
        self.neck = bone_z(arm, "Neck")
        self.waist = self.spine + 0.04
        ys = [v.co.y for v in body.data.vertices if abs(v.co.z - self.hips) < 0.05]
        self.cy = (min(ys) + max(ys)) / 2
        sh = next(b for b in arm.data.bones if b.name.endswith("L_UpperArm"))
        self.arm_x = abs((arm.matrix_world @ sh.head_local).x)
        print(f"hips {self.hips:.3f} waist {self.waist:.3f} chest {self.chest:.3f} neck {self.neck:.3f} arm_x {self.arm_x:.3f}", flush=True)

    def angle(self, co):
        """0 = her front (-Y), pi = her back."""
        return math.atan2(co.x, -(co.y - self.cy))

    def neckline(self, kind, depth, th):
        base = self.neck - 0.035
        a = abs(th)
        if kind == "high":
            return self.neck + 0.03
        if kind == "square":
            return base - depth if a < math.radians(55) else base - depth * 0.5 if a < math.radians(110) else base - 0.04
        if kind == "v":
            return base - depth * max(0.0, 1 - a / math.radians(45)) - 0.01
        return base - depth * math.cos(min(a, math.pi / 2)) ** 2      # scoop


def cut(fig, look, part):
    """A copy of her body with only this part's faces, puffed out (keeps weights: follows her pose)."""
    ob = fig.body.copy()
    ob.data = fig.body.data.copy()
    bpy.context.collection.objects.link(ob)
    groups = ob.vertex_groups
    me = ob.data
    keep = set()
    sleeve = look.get("sleeve")
    for v in me.vertices:
        co = ob.matrix_world @ v.co
        t = weight_sum(v, groups, TORSO)
        a = weight_sum(v, groups, ARM)
        if part == "bodice":
            top = fig.neckline(*look["neck"], fig.angle(co))
            if look.get("straps"):
                top = min(top, fig.upper + 0.03)
            ok = fig.waist - 0.05 < co.z < top and t > 0.45
            if not sleeve:
                ok = ok and abs(co.x) < fig.arm_x - 0.012
            if ok:
                keep.add(v.index)
        elif part == "sleeve" and sleeve:
            # arms are along x in her T-pose: sleeve length as a share of shoulder -> wrist (0.55 m)
            if (a > 0.3 or t > 0.2) and abs(co.x) > fig.arm_x - 0.03 and abs(co.x) < fig.arm_x + 0.55 * sleeve \
                    and co.z > fig.upper - 0.08:
                keep.add(v.index)
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    drop = [f for f in bm.faces if not all(v.index in keep for v in f.verts)
            or me.materials[f.material_index].name != "F00_000_00_Body_00_SKIN"]
    bmesh.ops.delete(bm, geom=drop, context="FACES")
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    bm.normal_update()
    puff = look.get("puff", 0.006 if part == "bodice" else 0.008)
    for v in bm.verts:
        v.co += v.normal * puff
    bm.to_mesh(me)
    bm.free()
    me.materials.clear()
    ob.name = f"{look['name']}_{part}"
    return ob if len(me.polygons) else None


def skirt(fig, look):
    """Rings from the waist down: each fits round her hips/legs at that height (never narrower than the
    ring above: fabric falls past her legs), flared toward the hem, gathered or pleated."""
    body = fig.body
    pts = [body.matrix_world @ v.co for v in body.data.vertices]
    bins = 64
    top, hem = fig.waist, look["hem"]
    rows = max(8, int((top - hem) / 0.02))
    kind, amp, k = look["folds"]
    prev = [0.0] * bins
    verts, faces = [], []
    for j in range(rows + 1):
        z = top - (top - hem) * j / rows
        r = [0.0] * bins
        for p in pts:
            if abs(p.z - z) < 0.015:
                th = fig.angle(p)
                d = math.hypot(p.x, p.y - fig.cy)
                i = int((th + math.pi) / (2 * math.pi) * bins) % bins
                r[i] = max(r[i], d)
        # smooth round the body, then never narrower than above
        r = [max(r[(i - 1) % bins], r[i], r[(i + 1) % bins]) for i in range(bins)]
        r = [max(r[i], prev[i]) if j else r[i] for i in range(bins)]
        prev = r
        drop = top - z
        for i in range(bins):
            th = 2 * math.pi * i / bins - math.pi
            t = drop / max(0.01, top - hem)
            wave = math.sin(k * th) if kind == "gather" else (2 * abs(((k * th / (2 * math.pi)) % 1) - 0.5) * 2 - 1)
            rad = r[i] + 0.012 + look["flare"] * drop + amp * wave * min(1.0, t * 1.6)
            verts.append(Vector((math.sin(th) * rad, fig.cy - math.cos(th) * rad, z)))
    for j in range(rows):
        for i in range(bins):
            a, b = j * bins + i, j * bins + (i + 1) % bins
            faces.append((a, a + bins, b + bins, b))
    me = bpy.data.meshes.new(look["name"] + "_skirt")
    me.from_pydata([tuple(v) for v in verts], [], faces)
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new(me.name, me)
    bpy.context.collection.objects.link(ob)
    sol = ob.modifiers.new("cloth", "SOLIDIFY")
    sol.thickness = 0.003
    return ob


def straps(fig, look):
    objs = []
    for side in (-1, 1):
        x = side * 0.06
        pts = [Vector((x, fig.cy - 0.075, fig.upper + 0.02)), Vector((x * 1.15, fig.cy - 0.04, fig.neck - 0.005)),
               Vector((x * 1.2, fig.cy + 0.03, fig.neck - 0.01)), Vector((x, fig.cy + 0.07, fig.upper))]
        cu = bpy.data.curves.new("strap", "CURVE")
        cu.dimensions = "3D"
        sp = cu.splines.new("NURBS")
        sp.points.add(len(pts) - 1)
        for p, c in zip(sp.points, pts):
            p.co = (*c, 1)
        sp.use_endpoint_u = True
        cu.bevel_depth = 0.004
        ob = bpy.data.objects.new("strap", cu)
        bpy.context.collection.objects.link(ob)
        objs.append(ob)
    return objs


def lin(c):
    """Screen colour -> Blender's linear light (colours were washed out pale without this)."""
    return tuple(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c)


def material(look, colour, pattern):
    colour = lin(colour)
    if pattern and pattern[1] is not None:
        pattern = (pattern[0], lin(pattern[1]), pattern[2])
    m = bpy.data.materials.new(look["name"])
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.75
    kind, other, scale = pattern if pattern else (None, None, 0)
    col = (*colour, 1)
    if kind == "dots":
        vor = nt.nodes.new("ShaderNodeTexVoronoi")
        vor.inputs["Scale"].default_value = scale
        vor.feature = "DISTANCE_TO_EDGE" if False else "F1"
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.interpolation = "CONSTANT"
        ramp.color_ramp.elements[0].position = 0.0
        ramp.color_ramp.elements[0].color = (*other, 1)
        ramp.color_ramp.elements[1].position = 0.18
        ramp.color_ramp.elements[1].color = col
        nt.links.new(vor.outputs["Distance"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    elif kind == "plaid":
        co = nt.nodes.new("ShaderNodeTexCoord")
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(co.outputs["Object"], sep.inputs["Vector"])
        mix = None
        for axis in ("X", "Z"):
            w = nt.nodes.new("ShaderNodeMath")
            w.operation = "SINE"
            mul = nt.nodes.new("ShaderNodeMath")
            mul.operation = "MULTIPLY"
            mul.inputs[1].default_value = 150
            nt.links.new(sep.outputs[axis], mul.inputs[0])
            nt.links.new(mul.outputs[0], w.inputs[0])
            gt = nt.nodes.new("ShaderNodeMath")
            gt.operation = "GREATER_THAN"
            gt.inputs[1].default_value = 0.7
            nt.links.new(w.outputs[0], gt.inputs[0])
            if mix is None:
                mix = gt
            else:
                add = nt.nodes.new("ShaderNodeMath")
                add.operation = "MAXIMUM"
                nt.links.new(mix.outputs[0], add.inputs[0])
                nt.links.new(gt.outputs[0], add.inputs[1])
                mix = add
        mx = nt.nodes.new("ShaderNodeMix")
        mx.data_type = "RGBA"
        mx.inputs["A"].default_value = col
        mx.inputs["B"].default_value = (*other, 1)
        nt.links.new(mix.outputs[0], mx.inputs["Factor"])
        nt.links.new(mx.outputs["Result"], bsdf.inputs["Base Color"])
    else:
        bsdf.inputs["Base Color"].default_value = col
    if kind == "satin":
        bsdf.inputs["Roughness"].default_value = 0.32
        bsdf.inputs["Specular IOR Level"].default_value = 0.6
    if kind == "knit":
        wave = nt.nodes.new("ShaderNodeTexWave")
        wave.inputs["Scale"].default_value = 60
        wave.bands_direction = "X"
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.35
        nt.links.new(wave.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
        bsdf.inputs["Roughness"].default_value = 0.95
    return m


def arms_down(arm, angle=68):
    arm.data.pose_position = "POSE"
    for side, sign in (("L", 1), ("R", -1)):
        pb = next(p for p in arm.pose.bones if p.name.endswith(f"{side}_UpperArm"))
        b = pb.bone
        rot = Quaternion(Vector((0, 1, 0)), math.radians(angle * sign)).to_matrix()
        # her front is -Y: arm along +-X goes down (-Z)
        m3 = b.matrix_local.to_3x3()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (m3.inverted() @ rot @ m3).to_quaternion()
        lb = next(p for p in arm.pose.bones if p.name.endswith(f"{side}_LowerArm"))
        lm3 = lb.bone.matrix_local.to_3x3()
        lb.rotation_mode = "QUATERNION"
        lb.rotation_quaternion = (lm3.inverted() @ Quaternion(Vector((0, 0, 1)), math.radians(12 * sign)).to_matrix() @ lm3).to_quaternion()
    bpy.context.view_layer.update()


def main():
    src, hair_glb, out = sys.argv[sys.argv.index("--") + 1:]
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    enable("vrm")
    bpy.ops.import_scene.vrm(filepath=src)
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    arm.data.pose_position = "REST"
    bpy.context.view_layer.update()
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    body = next(o for o in meshes if o.name.lower().startswith("body"))
    for o in meshes:
        if "hair" in o.name.lower():
            o.hide_render = True
    # her clothes off (jacket, skirt); the painted camisole + tights stay under
    bm = bmesh.new()
    bm.from_mesh(body.data)
    names = [m.name for m in body.data.materials]
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if names[f.material_index] in ("Sanae_Jacket", "Sanae_Skirt")], context="FACES")
    bm.to_mesh(body.data)
    bm.free()
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=hair_glb)
    for o in set(bpy.data.objects) - before:
        if o.type == "MESH":
            m = bpy.data.materials.new("hair")
            m.use_nodes = True
            m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.012, 0.01, 0.01, 1)
            m.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.4
            o.data.materials.clear()
            o.data.materials.append(m)
    fig = Fig(body, arm)
    setup_render(fig)
    for look in LOOKS:
        made = []
        top_mat = material(look, look.get("top_colour", look["colour"]),
                           None if look.get("top_colour") else look.get("pattern"))
        skirt_mat = material(look, look["colour"], look.get("pattern"))
        for part in ("bodice", "sleeve"):
            ob = cut(fig, look, part)
            if ob:
                ob.data.materials.append(top_mat)
                made.append(ob)
        sk = skirt(fig, look)
        sk.data.materials.append(skirt_mat)
        made.append(sk)
        if look.get("straps"):
            for s in straps(fig, look):
                s.data.materials.append(top_mat)
                made.append(s)
        arms_down(arm)
        bpy.context.scene.render.filepath = str(out / f"dress_{look['name']}.png")
        bpy.ops.render.render(write_still=True)
        print("rendered", look["name"], flush=True)
        arm.data.pose_position = "REST"
        for ob in made:
            bpy.data.objects.remove(ob)


def setup_render(fig):
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 48
    scene.cycles.use_denoising = True
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "OPTIX"
    prefs.get_devices()
    for dev in prefs.devices:
        dev.use = dev.type == "OPTIX"
    scene.cycles.device = "GPU"
    scene.view_settings.view_transform = "Standard"
    world = bpy.data.worlds.new("w")
    scene.world = world
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.42, 0.40, 0.42, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.45
    at = Vector((0, fig.cy, 0.82))
    bpy.ops.object.light_add(type="AREA", location=at + Vector((0.9, -1.6, 0.9)))
    key = bpy.context.object
    key.data.size, key.data.energy = 1.6, 140
    key.rotation_euler = (at - key.location).to_track_quat("-Z", "Y").to_euler()
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    bpy.context.collection.objects.link(cam)
    cam.data.lens = 50
    cam.location = at + Vector((0.55, -3.0, 0.08))
    cam.rotation_euler = (at - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam
    scene.render.resolution_x, scene.render.resolution_y = 460, 820


main()
