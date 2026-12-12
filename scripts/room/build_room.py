"""Build her room in Blender from the CC0 assets and render it from her screen's camera (run by Blender).

    "C:\\Program Files\\Blender Foundation\\Blender 5.3\\blender.exe" -b --factory-startup ^
        --python scripts\\room\\build_room.py -- [--times day,golden,evening,night] [--samples 128] [--blend]

Writes dashboard/public/room/<time>.png (1280x800, RGBA: the window is see-through, so the live sky the
page draws shows through it). CPU only (the GPU is left to her models). The camera matches the page's
stage camera (dashboard/src/avatar/main.ts, frameModel: side "left"; the page mirrors the picture for
"right"). Blender is Z-up: three.js (x, y, z) = Blender (x, -y, z) swapped -> Blender (x, -z_three, y_three).
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "models" / "room"
OUT = ROOT / "dashboard" / "public" / "room"

# the page's stage camera, in three.js coordinates (x right, y up, z toward the viewer)
CAM_POS = (0.4408, 1.3017, 2.4437)
CAM_AT = (0.4408, 1.2517, 0.0)
FOV_Y = 22.0
SIZE = (1280, 800)

WALL_Y = 1.45            # back wall (three.js z = -1.45 -> Blender y = +1.45)
CEILING = 2.6
WIN_X, WIN_W, WIN_BOTTOM, WIN_TOP = 0.8, 0.95, 0.95, 1.72


def b(x: float, y: float, z: float) -> Vector:
    """three.js point -> Blender point."""
    return Vector((x, -z, y))


# ----- materials -----
def image_node(nodes, path: Path, colour: bool):
    n = nodes.new("ShaderNodeTexImage")
    n.image = bpy.data.images.load(str(path), check_existing=True)
    n.image.colorspace_settings.name = "sRGB" if colour else "Non-Color"
    n.projection = "BOX"
    n.projection_blend = 0.25
    return n


def textured(name: str, folder: str, tile: float, tint=(1, 1, 1, 1), rough_mul: float = 1.0) -> bpy.types.Material:
    """A PBR material from a Poly Haven texture, laid out by world position (metres / tile)."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    bsdf = nodes["Principled BSDF"]
    coord = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value = (1 / tile, 1 / tile, 1 / tile)
    links.new(coord.outputs["Object"], mapping.inputs["Vector"])
    tex = ASSETS / "textures" / folder
    diff = image_node(nodes, next(tex.glob("diff.*")), True)
    links.new(mapping.outputs["Vector"], diff.inputs["Vector"])
    mix = nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.blend_type = "MULTIPLY"
    mix.inputs["Factor"].default_value = 1.0
    mix.inputs[7].default_value = tint
    links.new(diff.outputs["Color"], mix.inputs[6])
    links.new(mix.outputs[2], bsdf.inputs["Base Color"])
    rough_files = list(tex.glob("rough.*"))
    if rough_files:
        rough = image_node(nodes, rough_files[0], False)
        links.new(mapping.outputs["Vector"], rough.inputs["Vector"])
        mul = nodes.new("ShaderNodeMath")
        mul.operation = "MULTIPLY"
        mul.inputs[1].default_value = rough_mul
        links.new(rough.outputs["Color"], mul.inputs[0])
        links.new(mul.outputs[0], bsdf.inputs["Roughness"])
    nor_files = list(tex.glob("nor.*"))
    if nor_files:
        nor = image_node(nodes, nor_files[0], False)
        links.new(mapping.outputs["Vector"], nor.inputs["Vector"])
        nmap = nodes.new("ShaderNodeNormalMap")
        nmap.inputs["Strength"].default_value = 0.6
        links.new(nor.outputs["Color"], nmap.inputs["Color"])
        links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    return m


def plain(name: str, colour, rough: float = 0.5, emit=None, strength: float = 0.0, transmission: float = 0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = colour
    bsdf.inputs["Roughness"].default_value = rough
    if transmission:
        bsdf.inputs["Transmission Weight"].default_value = transmission
    if emit is not None:
        bsdf.inputs["Emission Color"].default_value = emit
        bsdf.inputs["Emission Strength"].default_value = strength
    return m


# ----- geometry (vertices in world space, objects at the origin, so "Object" coordinates = metres) -----
def box(name: str, lo: Vector, hi: Vector, mat) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector((lo.x if v.co.x < 0 else hi.x, lo.y if v.co.y < 0 else hi.y, lo.z if v.co.z < 0 else hi.z))
    bm.to_mesh(mesh)
    bm.free()
    ob = bpy.data.objects.new(name, mesh)
    ob.data.materials.append(mat)
    bpy.context.collection.objects.link(ob)
    return ob


def curtain(name: str, x0: float, x1: float, z0: float, z1: float, y: float, mat, folds: int = 7):
    """A hanging curtain: a wavy sheet (gathered folds)."""
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    nx, nz = folds * 24, 16
    rows = []
    for j in range(nz + 1):
        z = z0 + (z1 - z0) * j / nz
        row = []
        for i in range(nx + 1):
            t = i / nx
            x = x0 + (x1 - x0) * t
            dy = (0.022 * math.sin(t * folds * 2 * math.pi) + 0.008 * math.sin(t * folds * 5.3 * math.pi + j * 0.4)) * (0.75 + 0.25 * (j / nz))
            row.append(bm.verts.new((x, y + dy, z)))
        rows.append(row)
    for j in range(nz):
        for i in range(nx):
            bm.faces.new((rows[j][i], rows[j][i + 1], rows[j + 1][i + 1], rows[j + 1][i]))
    bm.to_mesh(mesh)
    bm.free()
    ob = bpy.data.objects.new(name, mesh)
    ob.data.materials.append(mat)
    mod = ob.modifiers.new("thick", "SOLIDIFY")
    mod.thickness = 0.006
    sub = ob.modifiers.new("smooth", "SUBSURF")
    sub.levels = 1
    sub.render_levels = 2
    bpy.context.collection.objects.link(ob)
    for p in mesh.polygons:
        p.use_smooth = True
    return ob


def import_model(name: str, width: float | None = None, height: float | None = None,
                 at: Vector = Vector((0, 0, 0)), turn: float = 0.0) -> list[bpy.types.Object]:
    """Import a Poly Haven model, scale it (by width along x or height), stand it on `at` (bottom centre)."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(ASSETS / "models" / name / f"{name}.gltf"))
    new = [o for o in bpy.data.objects if o not in before]
    roots = [o for o in new if o.parent is None]
    pivot = bpy.data.objects.new(f"{name}_pivot", None)
    bpy.context.collection.objects.link(pivot)
    for o in roots:
        o.parent = pivot
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in new if o.type == "MESH" for c in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    size = hi - lo
    s = width / size.x if width else (height / size.z if height else 1.0)
    centre = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    for o in roots:
        o.location -= centre
    pivot.scale = (s, s, s)
    pivot.rotation_euler = (0, 0, math.radians(turn))
    pivot.location = at
    bpy.context.view_layer.update()
    return new


def top_surfaces(objs, x: float, y: float) -> list[float]:
    """Heights of the surfaces you could set something on, at (x, y), from the top down (shelf boards)."""
    deps = bpy.context.evaluated_depsgraph_get()
    found, z = [], 2.5
    while z > 0.05:
        hit, loc, *_ = bpy.context.scene.ray_cast(deps, Vector((x, y, z)), Vector((0, 0, -1)))
        if not hit:
            break
        found.append(loc.z)
        z = loc.z - 0.08
    return found


# ----- the room -----
def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    plaster = textured("plaster", "painted_plaster_wall", 1.6, tint=(0.93, 0.86, 0.76, 1))
    floor_mat = textured("floor", "wood_floor", 1.4, rough_mul=0.9)
    linen = plain("curtain fabric", (0.86, 0.8, 0.7, 1), 0.85)
    linen.node_tree.nodes["Principled BSDF"].inputs["Sheen Weight"].default_value = 0.4
    paint = plain("window paint", (0.92, 0.91, 0.88, 1), 0.35)
    # back wall with the window hole, side walls, ceiling, floor, the wall behind the camera
    t = 0.12
    xl, xr = -2.4, 3.0
    wx0, wx1 = WIN_X - WIN_W / 2, WIN_X + WIN_W / 2
    box("wall_l", Vector((xl, WALL_Y, 0)), Vector((wx0, WALL_Y + t, CEILING)), plaster)
    box("wall_r", Vector((wx1, WALL_Y, 0)), Vector((xr, WALL_Y + t, CEILING)), plaster)
    box("wall_below", Vector((wx0, WALL_Y, 0)), Vector((wx1, WALL_Y + t, WIN_BOTTOM)), plaster)
    box("wall_above", Vector((wx0, WALL_Y, WIN_TOP)), Vector((wx1, WALL_Y + t, CEILING)), plaster)
    box("side_l", Vector((xl - t, -4, 0)), Vector((xl, WALL_Y + t, CEILING)), plaster)
    box("side_r", Vector((xr, -4, 0)), Vector((xr + t, WALL_Y + t, CEILING)), plaster)
    box("front", Vector((xl, -4 - t, 0)), Vector((xr, -4, CEILING)), plaster)
    box("ceiling", Vector((xl, -4, CEILING)), Vector((xr, WALL_Y + t, CEILING + t)), plain("ceiling", (0.9, 0.88, 0.84, 1), 0.9))
    box("floor", Vector((xl, -4, -t)), Vector((xr, WALL_Y, 0)), floor_mat)
    box("skirting", Vector((xl, WALL_Y - 0.015, 0)), Vector((xr, WALL_Y, 0.09)), paint)
    # window: frame, cross bars, sill (no glass: the page's sky shows through)
    f = 0.05
    box("frame_b", Vector((wx0 - f, WALL_Y - 0.03, WIN_BOTTOM - f)), Vector((wx1 + f, WALL_Y + t, WIN_BOTTOM)), paint)
    box("frame_t", Vector((wx0 - f, WALL_Y - 0.03, WIN_TOP)), Vector((wx1 + f, WALL_Y + t, WIN_TOP + f)), paint)
    box("frame_l", Vector((wx0 - f, WALL_Y - 0.03, WIN_BOTTOM)), Vector((wx0, WALL_Y + t, WIN_TOP)), paint)
    box("frame_r", Vector((wx1, WALL_Y - 0.03, WIN_BOTTOM)), Vector((wx1 + f, WALL_Y + t, WIN_TOP)), paint)
    box("bar_v", Vector((WIN_X - 0.015, WALL_Y + 0.04, WIN_BOTTOM)), Vector((WIN_X + 0.015, WALL_Y + 0.07, WIN_TOP)), paint)
    mid = WIN_BOTTOM + (WIN_TOP - WIN_BOTTOM) * 0.6
    box("bar_h", Vector((wx0, WALL_Y + 0.035, mid - 0.015)), Vector((wx1, WALL_Y + 0.075, mid + 0.015)), paint)
    box("sill", Vector((wx0 - 0.04, WALL_Y - 0.12, WIN_BOTTOM - f - 0.035)), Vector((wx1 + 0.04, WALL_Y, WIN_BOTTOM - f)), paint)
    # curtains and their rail
    rail = WIN_TOP + 0.16
    box("rail", Vector((wx0 - 0.42, WALL_Y - 0.1, rail)), Vector((wx1 + 0.42, WALL_Y - 0.08, rail + 0.02)), plain("rail", (0.25, 0.2, 0.17, 1), 0.4))
    curtain("curtain_l", wx0 - 0.4, wx0 + 0.05, 0.75, rail, WALL_Y - 0.1, linen)
    curtain("curtain_r", wx1 - 0.05, wx1 + 0.4, 0.75, rail, WALL_Y - 0.1, linen)
    # furniture (positions in three.js x; Blender y = distance from the wall)
    import_model("Sofa_01", width=1.72, at=b(0.45, 0, -WALL_Y + 0.42))
    import_model("throw_pillows_01", width=0.9, at=b(0.05, 0.42, -WALL_Y + 0.4))
    import_model("potted_plant_02", height=1.0, at=b(1.82, 0, -WALL_Y + 0.4), turn=20)
    shelf = import_model("Shelf_01", height=2.0, at=b(-1.0, 0, -WALL_Y + 0.17))
    levels = [z for z in top_surfaces(shelf, -0.75, WALL_Y - 0.15) if 0.4 < z < 1.95]
    if levels:
        import_model("book_encyclopedia_set_01", width=0.42, at=Vector((-0.8, WALL_Y - 0.15, levels[0])))
    if len(levels) > 1:
        import_model("ceramic_vase_03", height=0.3, at=Vector((-0.62, WALL_Y - 0.15, levels[1])))
        import_model("potted_plant_04", height=0.24, at=Vector((-0.95, WALL_Y - 0.15, levels[1])))
    if len(levels) > 2:
        import_model("book_encyclopedia_set_01", width=0.4, at=Vector((-0.75, WALL_Y - 0.15, levels[2])), turn=4)
    # a floor lamp between the shelf and the sofa
    metal = plain("lamp metal", (0.08, 0.07, 0.06, 1), 0.35)
    lx, ly = -0.42, WALL_Y - 0.5
    bpy.ops.mesh.primitive_cylinder_add(radius=0.012, depth=1.5, location=(lx, ly, 0.75))
    bpy.context.object.data.materials.append(metal)
    bpy.ops.mesh.primitive_cylinder_add(radius=0.15, depth=0.025, location=(lx, ly, 0.0125))
    bpy.context.object.data.materials.append(metal)
    shade = plain("lamp shade", (0.95, 0.88, 0.75, 1), 0.8, transmission=0.0)
    shade.node_tree.nodes["Principled BSDF"].inputs["Subsurface Weight"].default_value = 0.6
    bpy.ops.mesh.primitive_cone_add(radius1=0.22, radius2=0.14, depth=0.28, end_fill_type="NOTHING", location=(lx, ly, 1.52))
    bpy.context.object.data.materials.append(shade)
    bpy.context.object.modifiers.new("thick", "SOLIDIFY").thickness = 0.004
    bpy.ops.object.light_add(type="POINT", location=(lx, ly, 1.5))
    lamp = bpy.context.object
    lamp.name = "lamp_light"
    lamp.data.color = (1.0, 0.72, 0.42)
    lamp.data.shadow_soft_size = 0.06
    # string lights above the window
    bulbs = []
    n = 19
    for i in range(n):
        u = i / (n - 1)
        x = wx0 - 0.3 + (WIN_W + 0.6) * u
        z = rail + 0.12 - 0.13 * math.sin(math.pi * u)
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.016, location=(x, WALL_Y - 0.13, z), segments=12, ring_count=8)
        bulbs.append(bpy.context.object)
    bulb_mat = plain("bulbs", (1, 0.85, 0.6, 1), 0.3, emit=(1, 0.78, 0.45, 1), strength=0)
    for o in bulbs:
        o.data.materials.append(bulb_mat)
    # sun, ceiling fill, world
    bpy.ops.object.light_add(type="SUN")
    sun = bpy.context.object
    sun.name = "sun"
    sun.data.angle = math.radians(1.5)
    bpy.ops.object.light_add(type="AREA", location=(0.4, -0.6, CEILING - 0.02))
    fill = bpy.context.object
    fill.name = "fill"
    fill.data.size = 2.2
    world = bpy.data.worlds.new("world")
    bpy.context.scene.world = world
    world.use_nodes = True
    # camera
    pos, at = b(*CAM_POS), b(*CAM_AT)
    bpy.ops.object.camera_add(location=pos)
    cam = bpy.context.object
    cam.rotation_euler = (at - pos).to_track_quat("-Z", "Y").to_euler()
    cam.data.sensor_fit = "VERTICAL"
    cam.data.angle_y = math.radians(FOV_Y)
    cam.data.clip_start = 0.05
    bpy.context.scene.camera = cam
    return {"sun": sun, "fill": fill, "lamp": lamp, "bulbs": bulb_mat, "world": world}


# time of day: sun (elevation, heading, colour, strength), sky light, lamp + string lights, fill
TIMES = {
    "day": dict(sun=(30, 25, (1.0, 0.96, 0.9), 4.0), sky=((0.55, 0.7, 0.95), 2.0), lamp=0, bulbs=0.4, fill=((1, 0.97, 0.92), 90)),
    "golden": dict(sun=(9, 40, (1.0, 0.62, 0.32), 4.0), sky=((1.0, 0.55, 0.3), 1.6), lamp=0, bulbs=2.5, fill=((1, 0.66, 0.4), 45)),
    "evening": dict(sun=None, sky=((0.35, 0.3, 0.55), 0.12), lamp=45, bulbs=9, fill=((1, 0.75, 0.5), 4)),
    "night": dict(sun=None, sky=((0.08, 0.1, 0.22), 0.05), lamp=40, bulbs=9, fill=((1, 0.72, 0.45), 1.5)),
}


def light(parts, spec):
    sun = parts["sun"]
    if spec["sun"]:
        elev, heading, colour, strength = spec["sun"]
        sun.hide_render = False
        sun.data.color = colour
        sun.data.energy = strength
        # shine in through the window (from behind the back wall, toward the camera), a little from the right
        sun.rotation_euler = (math.radians(-(90 - elev)), 0, math.radians(heading))
    else:
        sun.hide_render = True
    colour, strength = spec["sky"]
    bg = parts["world"].node_tree.nodes["Background"]
    bg.inputs["Color"].default_value = (*colour, 1)
    bg.inputs["Strength"].default_value = strength
    parts["lamp"].data.energy = spec["lamp"]
    parts["lamp"].hide_render = spec["lamp"] == 0
    parts["bulbs"].node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = spec["bulbs"]
    fill_colour, fill_power = spec["fill"]
    parts["fill"].data.color = fill_colour
    parts["fill"].data.energy = fill_power


def render(times: list[str], samples: int, keep_blend: bool):
    parts = build()
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 8
    scene.render.resolution_x, scene.render.resolution_y = SIZE
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True              # the window is see-through
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.exposure = 0.6
    OUT.mkdir(parents=True, exist_ok=True)
    if keep_blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(ASSETS / "room.blend"))
    for name in times:
        light(parts, TIMES[name])
        scene.render.filepath = str(OUT / f"{name}.png")
        bpy.ops.render.render(write_still=True)
        print("rendered", name, flush=True)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--times", default=",".join(TIMES))
    p.add_argument("--samples", type=int, default=128)
    p.add_argument("--blend", action="store_true", help="also save models/room/room.blend")
    a = p.parse_args(argv)
    render([t for t in a.times.split(",") if t in TIMES], a.samples, a.blend)


main()
