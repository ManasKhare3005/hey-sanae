"""Build her room in Blender from the CC0 assets and render it from her screen's camera (run by Blender).

    "C:\\Program Files\\Blender Foundation\\Blender 5.3\\blender.exe" -b --factory-startup ^
        --python scripts\\room\\build_room.py -- [--times day,golden,evening,night] [--samples 128] [--blend]

Writes dashboard/public/room/<time>.png (1280x800, RGBA): the window opening is see-through, so the page's
live sky shows behind it. A real sky (Poly Haven HDRIs, see fetch_assets.py) lights the room. CPU by default; --gpu uses the RTX card. The camera matches the page's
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
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "models" / "room"
SKIES = ASSETS / "hdri"
OUT = ROOT / "dashboard" / "public" / "room"

# the page's stage camera, in three.js coordinates (x right, y up, z toward the viewer)
CAM_POS = (0.4408, 1.3017, 2.4437)
CAM_AT = (0.4408, 1.2517, 0.0)
FOV_Y = 22.0
SIZE = (1280, 800)

WALL_Y = 1.45            # back wall (three.js z = -1.45 -> Blender y = +1.45)
CEILING = 2.6
WIN_X, WIN_W, WIN_BOTTOM, WIN_TOP = 0.8, 0.95, 0.95, 1.72


# --layout roam: the room she walks around in (dashboard/src/avatar/roam.ts). The sofa moves left so the
# window is free to stand at, the shelf goes right, a wide camera sees the whole floor. Renders go to
# dashboard/public/room3d/ with a depth picture (her body is hidden behind furniture by it) and
# room.json (camera, her spots, the sofa seat). The plate is rendered PAD x bigger than the screen so
# the page can pan a little to keep her framed (camera.setViewOffset on the same crop).
ROAM = {
    "cam_pos": (0.25, 1.32, 3.7), "cam_at": (0.25, 0.92, -1.0), "fov_y": 38.0, "pad": 1.2,
    # sofa: centre x, width; window: centre x, width, bottom, top (bigger than the corner room's)
    "sofa": (-1.15, 2.0), "lamp": (-2.2, -1.3), "shelf": 2.42, "plant": (2.62, -0.3), "tree": (-2.05, -0.12),
    "window": (0.72, 1.4, 0.72, 1.97),
}
LAYOUT = "screen"
OUT3D = ROOT / "dashboard" / "public" / "room3d"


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


def textured(name: str, folder: str, tile: float, tint=(1, 1, 1, 1), rough_mul: float = 1.0,
             flat: float = 0.0) -> bpy.types.Material:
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
    even = nodes.new("ShaderNodeMix")                 # less blotchy: part of the colour is flat
    even.data_type = "RGBA"
    even.inputs["Factor"].default_value = flat
    even.inputs[7].default_value = tint
    links.new(mix.outputs[2], even.inputs[6])
    links.new(even.outputs[2], bsdf.inputs["Base Color"])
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
def box(name: str, lo: Vector, hi: Vector, mat, bevel: float = 0.0) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector((lo.x if v.co.x < 0 else hi.x, lo.y if v.co.y < 0 else hi.y, lo.z if v.co.z < 0 else hi.z))
    bm.to_mesh(mesh)
    bm.free()
    ob = bpy.data.objects.new(name, mesh)
    ob.data.materials.append(mat)
    if bevel:                                         # real edges catch a little light; sharp ones look CG
        mod = ob.modifiers.new("bevel", "BEVEL")
        mod.width = bevel
        mod.segments = 3
        mod.harden_normals = True
    bpy.context.collection.objects.link(ob)
    return ob


def curtain(name: str, x0: float, x1: float, z0: float, z1: float, y: float, mat, seed: int):
    """A hanging curtain: pleated tight under the rod, folds that widen and sway toward the hem."""
    import random

    rnd = random.Random(seed)
    # fold centres with uneven spacing, each with its own depth
    folds, x = [], 0.0
    while x < 1.0:
        w = rnd.uniform(0.07, 0.12)
        folds.append((x, w, rnd.uniform(0.7, 1.25)))
        x += w

    def depth(u: float, drop: float) -> float:
        d = 0.0
        for c, w, a in folds:
            k = (u - c) / w
            d += a * math.cos(k * math.pi) * math.exp(-(k * k) * 1.2)
        return d * (0.018 + 0.03 * drop)               # shallow pleats at the top, deeper lower down

    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    nx, nz = 220, 40
    rows = []
    for j in range(nz + 1):
        v = j / nz                                        # 0 = hem, 1 = top
        drop = 1 - v
        z = z0 + (z1 - z0) * v
        sway = 0.012 * math.sin(drop * 2.4 + seed) * drop
        row = []
        for i in range(nx + 1):
            u = i / nx
            flare = 1 + 0.06 * drop * (u - 0.5) * 2          # the hem spreads a little
            xx = x0 + (x1 - x0) * (0.5 + (u - 0.5) * flare)
            hem = -0.006 * math.sin(u * 37 + seed) * (drop ** 4)   # uneven hem line
            row.append(bm.verts.new((xx + sway, y + depth(u, drop), z + hem)))
        rows.append(row)
    for j in range(nz):
        for i in range(nx):
            bm.faces.new((rows[j][i], rows[j][i + 1], rows[j + 1][i + 1], rows[j + 1][i]))
    bm.to_mesh(mesh)
    bm.free()
    ob = bpy.data.objects.new(name, mesh)
    ob.data.materials.append(mat)
    mod = ob.modifiers.new("thick", "SOLIDIFY")
    mod.thickness = 0.004
    bpy.context.collection.objects.link(ob)
    for p in mesh.polygons:
        p.use_smooth = True
    return ob


def rod(x0: float, x1: float, y: float, z: float, mat):
    """A round curtain rod on two brackets, with ball ends."""
    bpy.ops.mesh.primitive_cylinder_add(radius=0.011, depth=x1 - x0, location=((x0 + x1) / 2, y, z),
                                        rotation=(0, math.pi / 2, 0), vertices=24)
    bpy.context.object.data.materials.append(mat)
    for x in (x0, x1):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.02, location=(x, y, z), segments=16, ring_count=10)
        bpy.ops.object.shade_smooth()
        bpy.context.object.data.materials.append(mat)
        bpy.ops.mesh.primitive_cylinder_add(radius=0.006, depth=WALL_Y - y, location=(x + (0.06 if x < x1 else -0.06), (y + WALL_Y) / 2, z),
                                            rotation=(math.pi / 2, 0, 0), vertices=12)
        bpy.context.object.data.materials.append(mat)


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


def sky_world() -> dict:
    """The world: a real HDR sky lights the room; camera rays (the view out of the window) see the sharp
    photo of the same place instead."""
    world = bpy.data.worlds.new("world")
    bpy.context.scene.world = world
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    nodes.clear()
    coord = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    links.new(coord.outputs["Generated"], mapping.inputs["Vector"])
    hdr = nodes.new("ShaderNodeTexEnvironment")
    view = nodes.new("ShaderNodeTexEnvironment")
    for n in (hdr, view):
        links.new(mapping.outputs["Vector"], n.inputs["Vector"])
    light_bg = nodes.new("ShaderNodeBackground")
    view_bg = nodes.new("ShaderNodeBackground")
    links.new(hdr.outputs["Color"], light_bg.inputs["Color"])
    links.new(view.outputs["Color"], view_bg.inputs["Color"])
    path = nodes.new("ShaderNodeLightPath")
    mix = nodes.new("ShaderNodeMixShader")
    links.new(path.outputs["Is Camera Ray"], mix.inputs["Fac"])
    links.new(light_bg.outputs["Background"], mix.inputs[1])
    links.new(view_bg.outputs["Background"], mix.inputs[2])
    out = nodes.new("ShaderNodeOutputWorld")
    links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return {"mapping": mapping, "hdr": hdr, "view": view, "light_bg": light_bg, "view_bg": view_bg}


# ----- the room -----
def cushion(name: str, lo: Vector, hi: Vector, mat, round_: float = 0.05, tilt: float = 0.0) -> bpy.types.Object:
    """A soft upholstered block: bevelled, then smoothed (subdivision) so the edges are plump, not boxy.
    tilt: lean back (radians, around the block's bottom back edge; Blender +y = toward the wall)."""
    ob = box(name, lo, hi, mat)
    bev = ob.modifiers.new("bevel", "BEVEL")
    bev.width = round_
    bev.segments = 2
    sub = ob.modifiers.new("soft", "SUBSURF")
    sub.levels = sub.render_levels = 2
    for poly in ob.data.polygons:
        poly.use_smooth = True
    if tilt:
        pivot = Vector(((lo.x + hi.x) / 2, hi.y, lo.z))
        for v in ob.data.vertices:
            v.co = pivot + Matrix.Rotation(tilt, 3, "X") @ (v.co - pivot)
    return ob


def sofa_modern(cx: float, width: float, colour=(0.42, 0.5, 0.4, 1)) -> list[bpy.types.Object]:
    """Her sofa: a modern three-seater with soft cushions, against the back wall at x = cx (three.js),
    seat 0.45 m high (her sitting clip expects a real seat height), wooden legs. Parented to Sofa_pivot so
    room.json lists it as something to walk around."""
    fabric = textured("sofa fabric", "rough_linen", 0.22, tint=colour, flat=0.6)
    fb = fabric.node_tree.nodes["Principled BSDF"]
    fb.inputs["Sheen Weight"].default_value = 0.6
    fb.inputs["Sheen Tint"].default_value = (1, 1, 1, 1)
    wood = plain("sofa legs", (0.16, 0.09, 0.05, 1), 0.45)
    x0, x1 = cx - width / 2, cx + width / 2
    back, front = WALL_Y - 0.03, WALL_Y - 0.95             # Blender y: distance toward the room is smaller
    arm = 0.17
    parts = []
    # base box the cushions sit on, arms, back
    parts.append(cushion("sofa_base", Vector((x0 + 0.01, front + 0.02, 0.13)), Vector((x1 - 0.01, back, 0.31)), fabric, 0.03))
    parts.append(cushion("sofa_arm_l", Vector((x0, front, 0.13)), Vector((x0 + arm, back, 0.64)), fabric, 0.07))
    parts.append(cushion("sofa_arm_r", Vector((x1 - arm, front, 0.13)), Vector((x1, back, 0.64)), fabric, 0.07))
    parts.append(cushion("sofa_back", Vector((x0 + arm - 0.02, back - 0.2, 0.3)), Vector((x1 - arm + 0.02, back, 0.86)), fabric, 0.06))
    # two seat cushions and two back cushions, a hair apart, back ones leaning back
    inner0, inner1 = x0 + arm + 0.005, x1 - arm - 0.005
    mid = (inner0 + inner1) / 2
    for i, (a, c) in enumerate(((inner0, mid - 0.006), (mid + 0.006, inner1))):
        parts.append(cushion(f"sofa_seat{i}", Vector((a, front + 0.005, 0.3)), Vector((c, back - 0.19, 0.455)), fabric, 0.06))
        parts.append(cushion(f"sofa_backrest{i}", Vector((a + 0.01, back - 0.42, 0.45)), Vector((c - 0.01, back - 0.2, 0.9)),
                             fabric, 0.09, tilt=math.radians(-12)))
    # tapered legs, a little in from the corners
    for lx in (x0 + 0.07, x1 - 0.07):
        for ly in (front + 0.07, back - 0.07):
            bpy.ops.mesh.primitive_cone_add(radius1=0.022, radius2=0.03, depth=0.13, location=(lx, ly, 0.065), vertices=16)
            leg = bpy.context.object
            leg.data.materials.append(wood)
            parts.append(leg)
    pivot = bpy.data.objects.new("Sofa_pivot", None)
    bpy.context.collection.objects.link(pivot)
    for o in parts:
        o.parent = pivot
    return parts


def rug(cx: float, cz: float, w: float, d: float):
    """A woven rug in front of the sofa: a terracotta border round a cream middle (three.js centre, size)."""
    weave = textured("rug weave", "rough_linen", 0.1, tint=(0.66, 0.36, 0.22, 1), flat=0.45)
    border = textured("rug border", "rough_linen", 0.1, tint=(0.88, 0.8, 0.66, 1), flat=0.45)
    lo, hi = b(cx - w / 2, 0, cz + d / 2), b(cx + w / 2, 0.007, cz - d / 2)
    box("rug_border", lo, hi, border, bevel=0.003)
    m = 0.11
    box("rug_middle", Vector((lo.x + m, lo.y + m, 0.0)), Vector((hi.x - m, hi.y - m, 0.009)), weave, bevel=0.002)


def art_print(name: str, image: str, cx: float, cy: float, w: float, h: float, crop):
    """A framed photo print on the back wall (three.js centre x, y; size), showing part of one of the sky
    photos (crop = u0, v0, u1, v1 of the image): thin black frame, white mat."""
    frame = plain("print frame", (0.03, 0.03, 0.03, 1), 0.35)
    mat_w = plain("print mat", (0.92, 0.91, 0.88, 1), 0.8)
    y = WALL_Y
    box(f"{name}_frame", Vector((cx - w / 2, y - 0.025, cy - h / 2)), Vector((cx + w / 2, y, cy + h / 2)), frame, bevel=0.003)
    box(f"{name}_mat", Vector((cx - w / 2 + 0.02, y - 0.027, cy - h / 2 + 0.02)), Vector((cx + w / 2 - 0.02, y - 0.025, cy + h / 2 - 0.02)), mat_w)
    m = 0.06
    x0, x1, z0, z1 = cx - w / 2 + m, cx + w / 2 - m, cy - h / 2 + m, cy + h / 2 - m
    mesh = bpy.data.meshes.new(name)
    yy = y - 0.028
    mesh.from_pydata([(x0, yy, z0), (x1, yy, z0), (x1, yy, z1), (x0, yy, z1)], [], [(0, 1, 2, 3)])
    u0, v0, u1, v1 = crop
    uv = mesh.uv_layers.new()
    for i, (u, v) in enumerate(((u0, v0), (u1, v0), (u1, v1), (u0, v1))):
        uv.data[i].uv = (u, v)
    photo = bpy.data.materials.new(f"{name} photo")
    photo.use_nodes = True
    nt = photo.node_tree
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(str(SKIES / image), check_existing=True)
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.6
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    mesh.materials.append(photo)
    ob = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(ob)


def furnish_roam() -> list[bpy.types.Object]:
    """Her room's furniture (--layout roam). Returns the sofa's objects (room.json reads its seat)."""
    sx, sw = ROAM["sofa"]
    sofa = sofa_modern(sx, sw)
    seat_front = -(WALL_Y - 0.95)
    import_model("throw_pillows_01", width=0.85, at=b(sx - 0.42, 0.45, -WALL_Y + 0.42))
    rug(sx + 0.5, seat_front + 0.42, 2.3, 1.35)
    # pictures above the sofa, a clock above the shelf
    art_print("print_l", "golden_view.jpg", sx - 0.32, 1.42, 0.62, 0.44, (0.30, 0.42, 0.42, 0.55))
    art_print("print_r", "day_view.jpg", sx + 0.36, 1.42, 0.34, 0.44, (0.55, 0.40, 0.62, 0.56))
    shx = ROAM["shelf"]
    import_model("wall_clock", width=0.3, at=b(shx, 1.82, -WALL_Y + 0.03))
    # the cube shelf with things in it
    shelf = import_model("wooden_display_shelves_01", height=1.5, at=b(shx, 0, -WALL_Y + 0.2), turn=90)
    cols = [shx - 0.33, shx, shx + 0.33]
    levels = [z for z in top_surfaces(shelf, shx - 0.33, WALL_Y - 0.18) if 0.3 < z < 1.6]
    things = [("book_encyclopedia_set_01", "width", 0.26, 0), ("potted_plant_04", "height", 0.22, 1), ("standing_picture_frame_02", "height", 0.24, 2),
              ("ceramic_vase_03", "height", 0.27, 0), ("book_encyclopedia_set_01", "width", 0.26, 2), ("wicker_basket_01", "width", 0.26, 1)]
    for i, (name, how, size, col) in enumerate(things):
        if i // 2 + 0 < len(levels):
            lvl = levels[min(len(levels) - 1, i // 2)]
            kw = {how: size}
            import_model(name, at=Vector((cols[col], WALL_Y - 0.2, lvl)), turn=(i * 7) % 15 - 7, **kw)
    # plants: a little tree in the corner by the sofa, a big leafy one by the shelf
    tx, tz = ROAM["tree"]
    import_model("potted_plant_01", height=1.45, at=b(tx, 0, tz), turn=30)
    px, pz = ROAM["plant"]
    import_model("potted_plant_02", height=0.95, at=b(px, 0, pz), turn=20)
    # her blanket basket at the sofa's end
    basket = import_model("wicker_basket_02", width=0.5, at=b(sx + sw / 2 + 0.24, 0, -WALL_Y + 0.4), turn=-10)
    for o in basket:                                       # just the basket, its lid off and away
        if "lid" in o.name:
            bpy.data.objects.remove(o, do_unlink=True)
    return sofa


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    plaster = textured("plaster", "painted_plaster_wall", 1.6, tint=(0.9, 0.84, 0.75, 1), flat=0.55)
    floor_mat = textured("floor", "wood_floor", 1.4, rough_mul=0.9)
    linen = textured("curtain fabric", "rough_linen", 0.35, tint=(0.93, 0.88, 0.8, 1), flat=0.5)
    cloth = linen.node_tree.nodes["Principled BSDF"]
    cloth.inputs["Sheen Weight"].default_value = 0.5
    cloth.inputs["Subsurface Weight"].default_value = 0.25     # light glows through thin cloth
    cloth.inputs["Subsurface Radius"].default_value = (0.02, 0.015, 0.01)
    paint = plain("window paint", (0.9, 0.89, 0.86, 1), 0.4)
    brass = plain("rod", (0.55, 0.42, 0.25, 1), 0.3)
    brass.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value = 1.0
    # back wall with the window hole, side walls, ceiling, floor, the wall behind the camera
    t = 0.14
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
    box("skirting", Vector((xl, WALL_Y - 0.015, 0)), Vector((xr, WALL_Y, 0.1)), paint, bevel=0.004)
    # window: casing (trim) on the wall around the opening, a frame set into it, two casement sashes with
    # glass and a handle, a stool (inner sill) with an apron under it. The opening is see-through (alpha):
    # the page's live sky shows behind it.
    glass = bpy.data.materials.new("glass")
    glass.use_nodes = True
    gn, gl = glass.node_tree.nodes, glass.node_tree.links
    gn.clear()
    clear = gn.new("ShaderNodeBsdfTransparent")
    shine = gn.new("ShaderNodeBsdfGlossy")
    shine.inputs["Roughness"].default_value = 0.03
    fres = gn.new("ShaderNodeFresnel")
    fres.inputs["IOR"].default_value = 1.5
    gmix = gn.new("ShaderNodeMixShader")
    gout = gn.new("ShaderNodeOutputMaterial")
    gl.new(fres.outputs["Fac"], gmix.inputs["Fac"])
    gl.new(clear.outputs["BSDF"], gmix.inputs[1])
    gl.new(shine.outputs["BSDF"], gmix.inputs[2])
    gl.new(gmix.outputs["Shader"], gout.inputs["Surface"])
    steel = plain("handle", (0.75, 0.74, 0.72, 1), 0.25)
    steel.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value = 1.0
    room_face = WALL_Y
    cw, cd = 0.075, 0.02                                # casing width and how far it stands off the wall
    # casing: sides, a head with a small cap, no bottom piece (the stool and apron are there)
    box("casing_l", Vector((wx0 - cw, room_face - cd, WIN_BOTTOM - 0.03)), Vector((wx0, room_face, WIN_TOP + cw)), paint, 0.004)
    box("casing_r", Vector((wx1, room_face - cd, WIN_BOTTOM - 0.03)), Vector((wx1 + cw, room_face, WIN_TOP + cw)), paint, 0.004)
    box("head", Vector((wx0 - cw - 0.012, room_face - cd - 0.004, WIN_TOP)), Vector((wx1 + cw + 0.012, room_face, WIN_TOP + cw + 0.01)), paint, 0.004)
    box("head_cap", Vector((wx0 - cw - 0.025, room_face - cd - 0.018, WIN_TOP + cw + 0.01)),
        Vector((wx1 + cw + 0.025, room_face, WIN_TOP + cw + 0.032)), paint, 0.005)
    # stool and apron
    box("stool", Vector((wx0 - cw - 0.03, room_face - 0.06, WIN_BOTTOM - 0.028)), Vector((wx1 + cw + 0.03, WALL_Y + 0.05, WIN_BOTTOM)), paint, 0.006)
    box("apron", Vector((wx0 - cw, room_face - 0.016, WIN_BOTTOM - 0.028 - 0.085)), Vector((wx1 + cw, room_face, WIN_BOTTOM - 0.028)), paint, 0.004)
    # the fixed frame, set into the opening
    f0, f1 = WALL_Y + 0.05, WALL_Y + 0.1               # its depth in the wall
    ff = 0.035
    box("frame_t", Vector((wx0 + ff, f0, WIN_TOP - ff)), Vector((wx1 - ff, f1, WIN_TOP)), paint, 0.003)   # rails fit between the stiles
    box("frame_b", Vector((wx0 + ff, f0, WIN_BOTTOM)), Vector((wx1 - ff, f1, WIN_BOTTOM + ff)), paint, 0.003)
    box("frame_l", Vector((wx0, f0, WIN_BOTTOM)), Vector((wx0 + ff - 0.0005, f1, WIN_TOP)), paint, 0.003)
    box("frame_r", Vector((wx1 - ff + 0.0005, f0, WIN_BOTTOM)), Vector((wx1, f1, WIN_TOP)), paint, 0.003)
    # two sashes, each a frame around one pane, standing a little toward the room
    s0, s1 = WALL_Y + 0.035, WALL_Y + 0.08
    sw = 0.05
    xs = [wx0 + ff, WIN_X, wx1 - ff]
    zb, zt = WIN_BOTTOM + ff, WIN_TOP - ff
    for i in range(2):
        a, c = xs[i], xs[i + 1]
        box(f"sash{i}_t", Vector((a + sw, s0, zt - sw)), Vector((c - sw, s1, zt)), paint, 0.004)
        box(f"sash{i}_b", Vector((a + sw, s0, zb)), Vector((c - sw, s1, zb + sw * 1.25)), paint, 0.004)
        box(f"sash{i}_l", Vector((a, s0, zb)), Vector((a + sw - 0.0005, s1, zt)), paint, 0.004)
        box(f"sash{i}_r", Vector((c - sw + 0.0005, s0, zb)), Vector((c, s1, zt)), paint, 0.004)
        box(f"glass{i}", Vector((a + sw, (s0 + s1) / 2 - 0.002, zb + sw * 1.25)), Vector((c - sw, (s0 + s1) / 2 + 0.002, zt - sw)), glass)
    # a lever handle on the right sash
    hz = (zb + zt) / 2
    box("handle_base", Vector((WIN_X + 0.012, s0 - 0.012, hz - 0.035)), Vector((WIN_X + 0.032, s0, hz + 0.035)), steel, 0.003)
    box("handle_lever", Vector((WIN_X + 0.016, s0 - 0.03, hz - 0.11)), Vector((WIN_X + 0.028, s0 - 0.016, hz + 0.01)), steel, 0.004)
    sill_top = WIN_BOTTOM
    # curtains: beside the window (outside the casing), in front of the stool, ending under the apron
    rail = WIN_TOP + cw + 0.085
    cy = WALL_Y - 0.17
    cwid = 0.32 if LAYOUT == "roam" else 0.5            # curtain width (her room: a bigger window, slimmer curtains)
    rod(wx0 - cw - cwid - 0.05, wx1 + cw + cwid + 0.05, cy, rail, brass)
    hem = sill_top - 0.17
    curtain("curtain_l", wx0 - cw - cwid, wx0 - cw - 0.01, hem, rail - 0.015, cy + 0.01, linen, seed=3)
    curtain("curtain_r", wx1 + cw + 0.01, wx1 + cw + cwid, hem, rail - 0.015, cy + 0.01, linen, seed=8)
    # furniture (positions in three.js x; Blender y = distance from the wall)
    roam = LAYOUT == "roam"
    if roam:
        sofa = furnish_roam()
    else:
        sx, sz, sw = (0.45, -WALL_Y + 0.6, 1.72)
        sofa = import_model("Sofa_01", width=sw, at=b(sx, 0, sz))
        import_model("throw_pillows_01", width=0.9 * sw / 1.72, at=b(sx - 0.4 * sw / 1.72, 0.42, sz - 0.02))
        px, pz = (1.85, -WALL_Y + 0.42)
        import_model("potted_plant_02", height=1.0, at=b(px, 0, pz), turn=20)
        shx = -1.0
        shelf = import_model("Shelf_01", height=2.0, at=b(shx, 0, -WALL_Y + 0.17))
        levels = [z for z in top_surfaces(shelf, shx + 0.25, WALL_Y - 0.15) if 0.4 < z < 1.95]
        if levels:
            import_model("book_encyclopedia_set_01", width=0.42, at=Vector((shx + 0.2, WALL_Y - 0.15, levels[0])))
        if len(levels) > 1:
            import_model("ceramic_vase_03", height=0.3, at=Vector((shx + 0.38, WALL_Y - 0.15, levels[1])))
            import_model("potted_plant_04", height=0.24, at=Vector((shx + 0.05, WALL_Y - 0.15, levels[1])))
        if len(levels) > 2:
            import_model("book_encyclopedia_set_01", width=0.4, at=Vector((shx + 0.25, WALL_Y - 0.15, levels[2])), turn=4)
    # a floor lamp between the shelf and the sofa: the shade glows when it's on
    metal = plain("lamp metal", (0.06, 0.055, 0.05, 1), 0.3)
    metal.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value = 0.8
    lx, ly = (ROAM["lamp"][0], -ROAM["lamp"][1]) if roam else (-0.45, WALL_Y - 0.55)
    bpy.ops.mesh.primitive_cylinder_add(radius=0.011, depth=1.42, location=(lx, ly, 0.73), vertices=20)
    bpy.context.object.data.materials.append(metal)
    bpy.ops.mesh.primitive_cylinder_add(radius=0.14, depth=0.022, location=(lx, ly, 0.011), vertices=40)
    bpy.context.object.data.materials.append(metal)
    shade = plain("lamp shade", (0.93, 0.87, 0.76, 1), 0.85, emit=(1, 0.75, 0.45, 1), strength=0)
    shade.node_tree.nodes["Principled BSDF"].inputs["Subsurface Weight"].default_value = 0.5
    bpy.ops.mesh.primitive_cone_add(radius1=0.21, radius2=0.15, depth=0.27, end_fill_type="NOTHING",
                                    location=(lx, ly, 1.5), vertices=64)
    bpy.ops.object.shade_smooth()
    bpy.context.object.data.materials.append(shade)
    bpy.context.object.modifiers.new("thick", "SOLIDIFY").thickness = 0.003
    bpy.ops.object.light_add(type="POINT", location=(lx, ly, 1.47))
    lamp = bpy.context.object
    lamp.name = "lamp_light"
    lamp.data.color = (1.0, 0.7, 0.42)
    lamp.data.shadow_soft_size = 0.05
    # fairy lights draped along the rod on a thin wire
    pts = []
    n = 24
    for i in range(n):
        u = i / (n - 1)
        x = wx0 - 0.45 + (WIN_W + 0.9) * u
        sag = 0.07 * abs(math.sin(math.pi * u * 3))      # three little swags
        pts.append(Vector((x, cy - 0.025, rail - 0.03 - sag)))
    curve = bpy.data.curves.new("wire", "CURVE")
    curve.dimensions = "3D"
    curve.bevel_depth = 0.0012
    spline = curve.splines.new("POLY")
    spline.points.add(len(pts) - 1)
    for sp, p in zip(spline.points, pts):
        sp.co = (*p, 1)
    wire = bpy.data.objects.new("wire", curve)
    wire.data.materials.append(plain("wire", (0.05, 0.05, 0.04, 1), 0.5))
    bpy.context.collection.objects.link(wire)
    bulb_mat = plain("bulbs", (1, 0.9, 0.7, 1), 0.2, emit=(1, 0.72, 0.4, 1), strength=0)
    for p in pts[1:-1:1]:
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.0085, location=p - Vector((0, 0, 0.012)), segments=10, ring_count=6)
        bpy.context.object.data.materials.append(bulb_mat)
    # light from the rest of the room (behind the camera): soft and dim; a portal in the window for clean sky light
    bpy.ops.object.light_add(type="AREA", location=(0.4, -3.2, 1.7))
    fill = bpy.context.object
    fill.name = "fill"
    fill.data.shape = "RECTANGLE"
    fill.data.size, fill.data.size_y = 3.5, 1.6
    fill.rotation_euler = (math.radians(90), 0, 0)               # facing the back wall
    bpy.ops.object.light_add(type="AREA", location=(WIN_X, WALL_Y + t + 0.01, (WIN_BOTTOM + WIN_TOP) / 2))
    portal = bpy.context.object
    portal.data.shape = "RECTANGLE"
    portal.data.size, portal.data.size_y = WIN_W, WIN_TOP - WIN_BOTTOM
    portal.data.cycles.is_portal = True
    portal.rotation_euler = (math.radians(90), 0, 0)              # the light comes in toward -y
    world = sky_world()
    # camera, with a real lens: she's in focus, the room a touch soft, the view outside softer
    pos, at = (b(*ROAM["cam_pos"]), b(*ROAM["cam_at"])) if roam else (b(*CAM_POS), b(*CAM_AT))
    bpy.ops.object.camera_add(location=pos)
    cam = bpy.context.object
    cam.rotation_euler = (at - pos).to_track_quat("-Z", "Y").to_euler()
    cam.data.sensor_fit = "VERTICAL"
    fov = ROAM["fov_y"] if roam else FOV_Y
    pad = ROAM["pad"] if roam else 1.0
    cam.data.angle_y = 2 * math.atan(math.tan(math.radians(fov) / 2) * pad)
    cam.data.clip_start = 0.05
    cam.data.dof.use_dof = not roam             # she walks all over: everything in focus
    cam.data.dof.focus_distance = (pos - b(CAM_POS[0], 1.3, 0.0)).length
    cam.data.dof.aperture_fstop = 4.0
    bpy.context.scene.camera = cam
    return {"fill": fill, "lamp": lamp, "bulbs": bulb_mat, "shade": shade, "world": world, "sofa": sofa, "cam": cam}


# time of day: the sky (which way the window looks: u of the panorama at the window's centre; sky light;
# brightness of the view), lamp, fairy lights, shade glow, room fill, exposure
TIMES = {
    "day": dict(look=0.37, sky=1.0, view=1.0, lamp=0, bulbs=0.6, shade=0, fill=((1, 0.97, 0.92), 60), exposure=0.9),
    "golden": dict(look=0.53, sky=1.6, view=1.0, lamp=0, bulbs=2.5, shade=0, fill=((1, 0.7, 0.45), 30), exposure=1.0),
    "evening": dict(look=0.585, sky=2.5, view=0.85, lamp=40, bulbs=7, shade=1.2, fill=((1, 0.72, 0.48), 12), exposure=0.7),
    "night": dict(look=0.36, sky=4.0, view=0.22, lamp=40, bulbs=8, shade=1.4, fill=((1, 0.7, 0.45), 6), exposure=0.5),
}


def light(parts, name, spec):
    w = parts["world"]
    w["hdr"].image = bpy.data.images.load(str(SKIES / f"{name}.hdr"), check_existing=True)
    w["view"].image = bpy.data.images.load(str(SKIES / f"{name}_view.jpg"), check_existing=True)
    # Blender's panorama: turned by theta about z, the window (facing +y) sees u = (pi/2 - theta) / 2pi (mod 1),
    # checked against renders (u 0.72 showed the rocks at 0.22)
    theta = math.pi / 2 - 2 * math.pi * spec["look"]
    w["mapping"].inputs["Rotation"].default_value = (0, 0, theta)
    w["light_bg"].inputs["Strength"].default_value = spec["sky"]
    # the photo is already tone-mapped: undo the exposure so it looks like itself
    w["view_bg"].inputs["Strength"].default_value = spec["view"] / (2 ** spec["exposure"])
    parts["lamp"].data.energy = spec["lamp"]
    parts["lamp"].hide_render = spec["lamp"] == 0
    parts["bulbs"].node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = spec["bulbs"]
    parts["shade"].node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = spec["shade"]
    fill_colour, fill_power = spec["fill"]
    parts["fill"].data.color = fill_colour
    parts["fill"].data.energy = fill_power
    bpy.context.scene.view_settings.exposure = spec["exposure"]


def nvidia_driver() -> float | None:
    """The NVIDIA driver's major version (e.g. 576.76 -> 576.76), or None if there's no nvidia-smi."""
    import subprocess

    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=10).stdout.split()
        return float(out[0]) if out else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def render(times: list[str], samples: int, keep_blend: bool, scale: int, gpu: bool = False):
    parts = build()
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    if gpu:                                            # OptiX on the RTX card (Manas: fine for one-off renders)
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("OPTIX", "CUDA"):
            try:
                prefs.compute_device_type = kind
            except TypeError:
                continue
            prefs.get_devices()
            devices = [d for d in prefs.devices if d.type == kind]
            if devices:
                for d in prefs.devices:
                    d.use = d.type == kind
                scene.cycles.device = "GPU"
                print("rendering on", kind, [d.name for d in devices], flush=True)
                break
        drv = nvidia_driver()
        if drv is not None and drv < 580:            # Blender 5.3's Cycles needs 580+: it falls back to the CPU silently
            print(f"WARNING: NVIDIA driver {drv} is older than 580, so Cycles renders on the CPU (slow); update the driver to use the GPU", flush=True)
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 10
    scene.cycles.sample_clamp_indirect = 8
    roam = LAYOUT == "roam"
    out_dir = OUT3D if roam else OUT
    size = (round(SIZE[0] * ROAM["pad"]), round(SIZE[1] * ROAM["pad"])) if roam else SIZE
    scene.render.resolution_x, scene.render.resolution_y = size
    scene.render.resolution_percentage = scale
    scene.render.film_transparent = True              # the window is see-through: the page's live sky is behind it
    scene.cycles.film_transparent_glass = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    out_dir.mkdir(parents=True, exist_ok=True)
    if roam:
        write_room_json(parts, size)
    if keep_blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(ASSETS / "room.blend"))
    for name in times:
        light(parts, name, TIMES[name])
        scene.render.filepath = str(out_dir / f"{name}.png")
        bpy.ops.render.render(write_still=True)
        print("rendered", name, flush=True)
    if roam:
        render_depth(out_dir / "depth.exr")


def bounds3(objs) -> tuple[Vector, Vector]:
    """World bounding box of some objects, in three.js coordinates (lo, hi)."""
    pts = [o.matrix_world @ Vector(c) for o in objs if o.type == "MESH" for c in o.bound_box]
    xs = [p.x for p in pts]
    ys = [p.z for p in pts]
    zs = [-p.y for p in pts]
    return Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs)))


def write_room_json(parts, size):
    """What the page needs to put her in the picture: the camera, the sofa seat, the window, places to be,
    and the furniture footprints to walk around (all three.js coordinates, metres)."""
    import json

    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    sofa_objs = [o for o in parts["sofa"] if o.type == "MESH"]
    lo, hi = bounds3(sofa_objs)
    sx = (lo.x + hi.x) / 2
    sz = (lo.z + hi.z) / 2

    def down(x, z, top=1.2):
        hit, loc, *_ = bpy.context.scene.ray_cast(deps, b(x, top, z), Vector((0, 0, -1)))
        return loc.z if hit else None

    def toward_back(x, y, z):          # from the front of the sofa toward the wall (three -z = Blender +y)
        hit, loc, *_ = bpy.context.scene.ray_cast(deps, b(x, y, z), Vector((0, 1, 0)))
        return -loc.y if hit else None

    seat_y = down(sx - 0.3, sz + 0.05) or 0.45      # on a cushion, not the gap between two
    front = toward_back(sx - 0.3, seat_y - 0.08, hi.z + 0.3) or hi.z
    back = toward_back(sx - 0.3, seat_y + 0.25, hi.z + 0.3) or lo.z
    obstacles = []
    for o in bpy.data.objects:
        if o.name.endswith("_pivot") and not o.name.startswith(("book", "ceramic", "potted_plant_04", "throw", "hanging", "wall_clock", "standing", "wicker_basket_01")):
            kids = [c for c in o.children_recursive if c.type == "MESH"]
            if kids:
                a, c = bounds3(kids)
                obstacles.append({"name": o.name[:-6], "x0": a.x, "z0": a.z, "x1": c.x, "z1": c.z, "top": c.y})
    lx, lz = ROAM["lamp"]
    obstacles.append({"name": "lamp", "x0": lx - 0.16, "z0": lz - 0.16, "x1": lx + 0.16, "z1": lz + 0.16, "top": 1.65})
    cam = parts["cam"]
    data = {
        "camera": {"pos": list(ROAM["cam_pos"]), "at": list(ROAM["cam_at"]), "fov_y": ROAM["fov_y"], "pad": ROAM["pad"],
                   "size": list(size), "crop": list(SIZE), "clip": [cam.data.clip_start, cam.data.clip_end]},
        "sofa": {"x": sx, "z": sz, "x0": lo.x, "x1": hi.x, "seat_y": seat_y, "front_z": front, "back_z": back, "top": hi.y},
        "window": {"x": WIN_X, "w": WIN_W, "bottom": WIN_BOTTOM, "top": WIN_TOP, "sill_z": -(WALL_Y - 0.06)},
        "walls": {"x0": -2.4, "x1": 3.0, "back_z": -WALL_Y, "front_z": 4.0},
        "obstacles": obstacles,
    }
    (OUT3D / "room.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    print("room.json", json.dumps(data["sofa"]), flush=True)


def render_depth(path: Path):
    """Distance from the camera plane for every pixel (metres, 0 where nothing is: the sky), one sample,
    no filtering so edges don't blend two depths."""
    scene = bpy.context.scene
    mat = bpy.data.materials.new("depth")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    camdata = nodes.new("ShaderNodeCameraData")
    emit = nodes.new("ShaderNodeEmission")
    out = nodes.new("ShaderNodeOutputMaterial")
    links.new(camdata.outputs["View Z Depth"], emit.inputs["Color"])
    links.new(emit.outputs["Emission"], out.inputs["Surface"])
    vl = bpy.context.view_layer
    vl.material_override = mat
    for o in bpy.data.objects:                         # lights would add nothing to an emission override
        if o.type == "LIGHT":
            o.hide_render = True
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.cycles.filter_width = 0.01
    scene.cycles.film_transparent_glass = False
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "32"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    vl.material_override = None
    print("rendered depth", flush=True)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--times", default=",".join(TIMES))
    p.add_argument("--samples", type=int, default=256)
    p.add_argument("--scale", type=int, default=100, help="resolution percent (50 for quick previews)")
    p.add_argument("--blend", action="store_true", help="also save models/room/room.blend")
    p.add_argument("--gpu", action="store_true", help="render on the NVIDIA card (OptiX/CUDA) if there is one")
    p.add_argument("--layout", default="screen", choices=["screen", "roam"], help="roam: the room she walks around in")
    a = p.parse_args(argv)
    global LAYOUT, WIN_X, WIN_W, WIN_BOTTOM, WIN_TOP
    LAYOUT = a.layout
    if LAYOUT == "roam":
        WIN_X, WIN_W, WIN_BOTTOM, WIN_TOP = ROAM["window"]
    render([t for t in a.times.split(",") if t in TIMES], a.samples, a.blend, a.scale, a.gpu)


main()
