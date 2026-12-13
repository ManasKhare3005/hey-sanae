r"""Sanae's hairstyles from locks, in Blender (headless):

    blender -b --factory-startup --python scripts/sanae3d/hair_styles.py -- <in.vrm> <out dir> [--only bun,...] [--render dir]

Each style is built like sculpted game hair: a cap over her scalp (so no skin shows between locks) and
tapered, slightly flat locks laid along paths over her head: fringe pieces, locks falling from the crown
(draped over her shoulders and back, not through them), locks pulled back to a tie, a bun wound from
locks, a three-strand braid. Lock tips are pointed and a little messy, like the reference pictures in
hair/. Every lock gets UVs along its length (the strand texture follows it).
Saved as <out dir>/<style>.glb in the model's world (hairstyles.py turns them round and puts them in
her VRM). --render: Cycles previews (front / back) per style.
"""
import argparse
import math
import random
import sys
from pathlib import Path

import addon_utils
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

STYLES = ("half_up", "bun", "bob_braid", "ponytail", "long_ponytail")


def args():
    p = argparse.ArgumentParser()
    p.add_argument("src")
    p.add_argument("out")
    p.add_argument("--only", default="")
    p.add_argument("--render", default="")
    return p.parse_args(sys.argv[sys.argv.index("--") + 1:])


def enable(name):
    for mod in addon_utils.modules():
        if mod.__name__.endswith("." + name) or mod.__name__ == name:
            addon_utils.enable(mod.__name__, default_set=True)
            return
    raise SystemExit(f"{name} add-on missing")


def bvh_of(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    return BVHTree.FromObject(obj, dg)


class Head:
    """Her head in Blender's world: centre, up / forward / left axes, scalp radius per direction."""

    def __init__(self, face, body, face_obj_mats):
        self.face, self.body = bvh_of(face), bvh_of(body)
        mw = face.matrix_world
        skin, eyes = [], []
        for poly in face.data.polygons:
            name = face_obj_mats[poly.material_index] if poly.material_index < len(face_obj_mats) else ""
            c = mw @ poly.center
            if "Face_00_SKIN" in name:
                skin.append(c)
            elif "EyeIris" in name:
                eyes.append(c)
        top = max(v.z for v in skin)
        self.U = Vector((0, 0, 1))
        eye = sum(eyes, Vector()) / len(eyes)
        xs = [v.x for v in skin]
        ys = [v.y for v in skin]
        self.C = Vector(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, top - 0.098))
        f = eye - self.C
        f.z = 0
        self.F = f.normalized()
        self.L = self.U.cross(self.F).normalized()        # her left or right: only used symmetrically
        self.top = top
        print(f"head C {tuple(round(x, 3) for x in self.C)} top {top:.3f} F {tuple(round(x, 2) for x in self.F)}", flush=True)

    def dir(self, az, el):
        a, e = math.radians(az), math.radians(el)
        return (math.cos(e) * (math.cos(a) * self.F + math.sin(a) * self.L) + math.sin(e) * self.U).normalized()

    def radius(self, d):
        # her face mesh is open at the back of the skull (VRoid's hair covered it): a ray through the
        # hole would hit the face from inside, on the far side -> only hits on this side count, and
        # misses get a smooth skull size (bigger toward the back, like a real head)
        hit = self.face.ray_cast(self.C + d * 0.4, -d, 0.37)
        if hit[0] is not None and (hit[0] - self.C).dot(d) > 0.03:
            return (hit[0] - self.C).length
        back = max(0.0, -d.dot(self.F))
        return 0.088 + 0.008 * back + 0.004 * max(0.0, d.dot(self.U))

    def at(self, az, el, off=0.004):
        d = self.dir(az, el)
        return self.C + d * (self.radius(d) + off)

    def hairline(self, az):
        """Elevation of her hairline: high at the forehead, above the ears at the sides, low at the nape."""
        a = math.radians(az)
        return -17.5 + 35 * math.cos(a) + 2.5 * math.cos(2 * a)

    def push_out(self, p, gap=0.006):
        """Keep a point outside her head and body (hair drapes over shoulders instead of through them)."""
        for tree in (self.face, self.body):
            hit = tree.find_nearest(p, 0.08)
            if hit[0] is not None:
                loc, n = hit[0], hit[1]
                if (p - loc).dot(n) < gap:
                    p = loc + n * gap
        return p


# ----- lock paths -----

def over(head, a0, e0, a1, e1, off0=0.004, off1=0.008, n=12):
    """Along the scalp from (a0, e0) to (a1, e1), offset growing (outer layers sit higher)."""
    d0, d1 = head.dir(a0, e0), head.dir(a1, e1)
    pts = []
    for i in range(n):
        t = i / (n - 1)
        d = d0.slerp(d1, t) if d0.angle(d1) > 1e-4 else d0
        r = head.radius(d) + off0 + (off1 - off0) * t
        pts.append(head.C + d * r)
    return pts


def fall(head, pts, length, n=18, out=0.0, lift=0.0, curl=0.0, sway=None, rng=None, ease=0.3):
    """Continue a path downward from its last point: blends from its heading toward straight down
    (ease = how fast), pushed out of her body as it goes; curl turns the end in (bob)."""
    pts = list(pts)
    d = (pts[-1] - pts[-2]).normalized() if len(pts) > 1 else -head.U
    d = (d + head.U * lift).normalized()
    step = length / n
    sway = sway or Vector()
    for i in range(n):
        t = (i + 1) / n
        p = pts[-1]
        radial = p - head.C
        radial.z = 0
        radial = radial.normalized() if radial.length > 1e-6 else head.F
        want = (-head.U + radial * out + sway * math.sin(t * math.pi)).normalized()
        if curl and t > 0.6:
            want = (want - radial * curl * (t - 0.6) * 2.5).normalized()
        d = d.lerp(want, ease).normalized()
        pts.append(head.push_out(p + d * step))
    return pts


def lock(path, width, thick=0.35, tip=0.04, bulge=0.25, rng=None, flick=0.0, head=None):
    """A tapered lock along a path: (points, widths, thickness ratio). Flick bends the tip outward."""
    if flick and head:
        n = len(path)
        for i in range(int(n * 0.75), n):
            t = (i - n * 0.75) / (n * 0.25)
            radial = path[i] - head.C
            radial.z *= 0.3
            path[i] = path[i] + radial.normalized() * flick * t * t
    ws = []
    n = len(path)
    for i in range(n):
        t = i / (n - 1)
        f = (1 - t ** 1.7) * (1 - bulge + bulge * math.sin(math.pi * min(1.0, t * 1.5)))
        ws.append(width * max(tip, f))
    return path, ws, thick


# ----- meshes -----

def build_mesh(name, locks, head, ring=8):
    verts, faces, uvs = [], [], []
    rnd = random.Random(7)
    for path, ws, thick in locks:
        if len(path) < 3:
            continue
        base = len(verts)
        u0 = rnd.random()
        total = sum((path[i + 1] - path[i]).length for i in range(len(path) - 1)) or 1.0
        acc = 0.0
        for i, p in enumerate(path):
            T = (path[min(i + 1, len(path) - 1)] - path[max(i - 1, 0)]).normalized()
            out = p - head.C
            if p.z < head.C.z:
                out.z *= max(0.0, 1 - (head.C.z - p.z) / 0.05)
            N = (out - T * out.dot(T))
            N = N.normalized() if N.length > 1e-6 else head.F
            B = T.cross(N).normalized()
            w = ws[i]
            if i:
                acc += (path[i] - path[i - 1]).length
            for k in range(ring):
                a = 2 * math.pi * k / ring
                verts.append(p + B * (w * math.cos(a)) + N * (w * thick * math.sin(a)))
                uvs.append((u0 + 0.3 * k / ring, acc / total * 3))
        for i in range(len(path) - 1):
            for k in range(ring):
                a, b = base + i * ring + k, base + i * ring + (k + 1) % ring
                faces.append((a, a + ring, b + ring, b))          # outward (her page draws front faces only)
        tip = base + (len(path) - 1) * ring
        faces.append(tuple(tip + k for k in range(ring)))   # close the tip
    return make_obj(name, verts, faces, uvs)


def outward(face, verts, centre):
    """Wind a quad so its normal points away from centre."""
    a, b, c = (verts[i] for i in face[:3])
    n = (b - a).cross(c - a)
    mid = sum((verts[i] for i in face), Vector()) / len(face)
    return face if n.dot(mid - centre) >= 0 else face[::-1]


def make_obj(name, verts, faces, uvs=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], faces)
    me.update()
    if uvs:
        uv = me.uv_layers.new(name="UVMap").data
        for poly in me.polygons:
            for li in poly.loop_indices:
                uv[li].uv = uvs[me.loops[li].vertex_index]
    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    for p in me.polygons:
        p.use_smooth = True
    return ob


def cap(head, skip=None, off=0.0035, n_az=72, n_el=22):
    """A shell over her scalp down to the hairline (hair-coloured, under the locks)."""
    verts, faces, uvs = [], [], []
    for i in range(n_az):
        az = 360 * i / n_az
        e0 = head.hairline(az) - 2
        for j in range(n_el):
            el = e0 + (89.5 - e0) * j / (n_el - 1)
            verts.append(head.at(az, el, off))
            uvs.append((i / n_az, j / n_el))
    for i in range(n_az):
        for j in range(n_el - 1):
            a, b = i * n_el + j, ((i + 1) % n_az) * n_el + j
            faces.append(outward((a, b, b + 1, a + 1), verts, head.C))
    return make_obj("cap", verts, faces, uvs)


def torus(centre, axis, R, r, n=24, m=8):
    axis = axis.normalized()
    e1 = axis.orthogonal().normalized()
    e2 = axis.cross(e1)
    verts, faces, mids = [], [], []
    for i in range(n):
        a = 2 * math.pi * i / n
        c = centre + (e1 * math.cos(a) + e2 * math.sin(a)) * R
        mids.append(c)
        radial = (c - centre).normalized()
        for k in range(m):
            b = 2 * math.pi * k / m
            verts.append(c + radial * (r * math.cos(b)) + axis * (r * math.sin(b)))
    for i in range(n):
        for k in range(m):
            a0, a1 = i * m + k, i * m + (k + 1) % m
            b0, b1 = ((i + 1) % n) * m + k, ((i + 1) % n) * m + (k + 1) % m
            faces.append(outward((a0, b0, b1, a1), verts, (mids[i] + mids[(i + 1) % n]) / 2))
    return make_obj("tie", verts, faces, [(0, 0)] * len(verts))


# ----- pieces shared by the styles -----

def fringe(head, rng, count=9, span=(-45, 45), part=20, down=-8, width=0.022, sweep=18, flick=0.006):
    """Fringe: from the crown-front over the forehead, swept away from the part."""
    out = []
    for i in range(count):
        az = span[0] + (span[1] - span[0]) * (i + rng.uniform(-0.3, 0.3)) / max(1, count - 1)
        side = 1 if az >= part else -1
        end = az + side * sweep * rng.uniform(0.5, 1.2)
        e_end = down + rng.uniform(-4, 6) + abs(az) * 0.12
        path = over(head, part + (az - part) * 0.3, 68, end, e_end, 0.006, 0.010 + 0.002 * rng.random(), 16)
        out.append(lock(path, width * rng.uniform(0.8, 1.2), 0.4, rng=rng, flick=flick, head=head))
    return out


def falling(head, rng, azs, end_z, crown_el=72, under=-12, width=0.03, out=0.05, curl=0.0, flick=0.004,
            jitter=1.0, layer=0.0, lift=0.0):
    """Locks from the crown down over the scalp, then falling to end_z (with a little mess)."""
    res = []
    for az in azs:
        a = az + rng.uniform(-4, 4) * jitter
        el_under = under - (25 if abs(((a + 180) % 360) - 180) > 120 else 0)   # the back curves lower
        path = over(head, a * 0.6, crown_el, a, el_under, 0.005 + layer, 0.009 + layer, 12)
        length = max(0.02, path[-1].z - end_z + rng.uniform(-0.03, 0.03) * jitter)
        path = fall(head, path, length, n=max(6, int(length / 0.012)), out=out, curl=curl, rng=rng, lift=lift,
                    sway=Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), 0)) * 0.08 * jitter)
        res.append(lock(path, width * rng.uniform(0.8, 1.25), 0.35, rng=rng, flick=flick * rng.uniform(0.5, 1.5), head=head))
    return res


def gathered(head, rng, to, azs, width=0.028, layer=0.0):
    """Locks from the hairline pulled back over the scalp to a tie at direction `to` (az, el)."""
    res = []
    for az in azs:
        e0 = head.hairline(az) + rng.uniform(0, 4)
        path = over(head, az, e0, to[0] + rng.uniform(-5, 5), to[1] + rng.uniform(-4, 4), 0.006 + layer, 0.016 + layer, 16)
        # a soft rise in the middle (hair pulled back has volume, it isn't painted on)
        for i, p in enumerate(path):
            s = math.sin(math.pi * i / (len(path) - 1))
            path[i] = p + (p - head.C).normalized() * (0.006 * s)
        res.append(lock(path, width * rng.uniform(0.85, 1.2), 0.3, tip=0.3, bulge=0.1, rng=rng))
    return res


def tail(head, rng, at, count, length, lift=0.6, spread=0.025, width=0.03, out=0.1, flick=0.01, wave=0.0, ease=0.18):
    """A ponytail / tuft: locks from the tie, rising (lift) then falling, fanned a little."""
    G = head.at(*at, off=0.012)
    radial = (G - head.C).normalized()
    res = []
    for i in range(count):
        jit = Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1))) * spread
        start = G + jit * 0.4
        first = start + (radial + head.U * lift + jit * 6).normalized() * 0.02
        path = fall(head, [start, first], length * rng.uniform(0.75, 1.1), n=max(8, int(length / 0.012)),
                    out=out, rng=rng, ease=ease, lift=lift * 0.3,
                    sway=Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), 0)) * (0.1 + wave))
        res.append(lock(path, width * rng.uniform(0.7, 1.3), 0.4, rng=rng, flick=flick * rng.uniform(0.3, 1.5), head=head))
    return res, G, radial


def bun(head, rng, at, R=0.035, count=12, width=0.03):
    """A bun wound from locks around the tie, with a few loose ends sticking out."""
    G = head.at(*at, off=0.01)
    A = (G - head.C).normalized()
    centre = G + A * 0.03
    e1 = A.orthogonal().normalized()
    e2 = A.cross(e1)
    res = []
    for i in range(count):
        th0 = 2 * math.pi * i / count + rng.uniform(-0.3, 0.3)
        pts = []
        turns = rng.uniform(1.1, 1.6)
        for k in range(20):
            t = k / 19
            th = th0 + 2 * math.pi * turns * t
            r = R * (1 - 0.35 * t) * rng.uniform(0.95, 1.05)
            h = (0.5 - t) * 0.035 + 0.012 * math.sin(th * 2)
            pts.append(centre + (e1 * math.cos(th) + e2 * math.sin(th)) * r + A * h)
        # the loose end sticks out
        tipdir = (pts[-1] - centre).normalized() + A * 0.6
        pts.append(pts[-1] + tipdir.normalized() * rng.uniform(0.015, 0.035))
        res.append(lock(pts, width * rng.uniform(0.8, 1.2), 0.5, tip=0.05, bulge=0.15, rng=rng))
    return res, G, A


def braid(head, rng, at, length, width=0.016, twists=5.5):
    """A three-strand braid hanging from `at`, ending in a small tuft."""
    S = head.at(*at, off=0.012)
    pts = fall(head, [S + head.U * 0.01, S], length, n=40, out=0.05, rng=rng, ease=0.5)
    res = []
    for s in range(3):
        path = []
        for i, p in enumerate(pts):
            t = i / (len(pts) - 1)
            T = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
            radial = p - head.C
            radial.z = 0
            N = radial.normalized()
            B = T.cross(N).normalized()
            ph = 2 * math.pi * twists * t + s * 2 * math.pi / 3
            amp = width * 0.9 * (1 - 0.4 * t)
            path.append(p + B * (amp * math.sin(ph)) + N * (amp * 0.5 * math.sin(2 * ph)))
        res.append((path, [width * (1 - 0.35 * i / len(path)) for i in range(len(path))], 0.7))
    end = pts[-1]
    tuft = []
    for k in range(5):
        p0 = end + head.U * 0.004
        path = fall(head, [p0 + head.U * 0.01, p0], rng.uniform(0.03, 0.05), n=8, out=0.4 * rng.uniform(-1, 1), rng=rng)
        tuft.append(lock(path, width * 0.8, 0.5, rng=rng))
    return res + tuft


def sides(clear, step):
    """Azimuths all round except the front +-clear degrees (her face)."""
    return [a for a in range(-180, 180, step) if abs(a) >= clear]


# ----- the styles (after the pictures in hair/) -----

def half_up(head, rng):
    """hair_1: long messy hair down, the top section pulled into a small spiky knot at the back."""
    locks = falling(head, rng, sides(48, 11), end_z=head.C.z - 0.33, width=0.034, out=0.06)
    locks += falling(head, rng, [-40, -30, 30, 40], end_z=head.C.z - 0.26, crown_el=55, under=-5, width=0.026, out=0.12)
    locks += gathered(head, rng, (180, 42), range(-60, 61, 12), width=0.026, layer=0.004)
    knot, G, A = tail(head, rng, (180, 42), 9, 0.07, lift=1.6, width=0.022, out=0.3, flick=0.015, ease=0.08)
    locks += knot
    # a centre part: locks from the part sweep out to frame her face (never across it)
    locks += [lock(over(head, a * 0.3, 72, a * 3.2, -8, 0.008, 0.013, 16), 0.022, 0.4, rng=rng, flick=0.008, head=head)
              for a in (-15, -11, 11, 15)]
    return locks, [torus(G + A * 0.004, A, 0.011, 0.004)]


def bun_style(head, rng):
    """hair_2: messy bun on top, hair pulled up, long tendrils by her face."""
    to = (180, 72)
    locks = gathered(head, rng, to, range(0, 360, 10), width=0.03)
    locks += gathered(head, rng, to, range(5, 360, 20), width=0.026, layer=0.004)
    b, G, A = bun(head, rng, to, R=0.034, count=13)
    locks += b
    for side in (-1, 1):
        for az, end in ((62, 0.24), (78, 0.3), (95, 0.2)):
            path = over(head, side * (az - 10), 30, side * az, -5, 0.008, 0.012, 10)
            path = fall(head, path, end, n=22, out=0.05, rng=rng, sway=Vector((side * 0.05, 0, 0)))
            locks.append(lock(path, 0.016, 0.4, rng=rng, flick=0.01, head=head))
    locks += fringe(head, rng, count=6, span=(-35, 30), part=-10, down=8, width=0.02, sweep=14)
    return locks, []


def bob_braid(head, rng):
    """hair_3: chin-length bob, ends turned under, heavy side fringe, a small braid at the back."""
    locks = falling(head, rng, sides(50, 10), end_z=head.C.z - 0.135, width=0.04, out=0.18, curl=0.35,
                    flick=0.0, jitter=0.5)
    locks += falling(head, rng, sides(60, 20), end_z=head.C.z - 0.115, width=0.036, out=0.2, curl=0.3,
                     flick=0.0, jitter=0.5, layer=0.004)
    locks += fringe(head, rng, count=11, span=(-55, 50), part=25, down=-6, width=0.026, sweep=22, flick=0.002)
    locks += braid(head, rng, (150, -25), 0.13)
    return locks, []


def ponytail(head, rng):
    """hair_4: high ponytail, short spiky layers at the sides, heavy spiky fringe."""
    to = (180, 50)
    locks = gathered(head, rng, to, range(60, 301, 12), width=0.03)
    locks += falling(head, rng, list(range(-100, -45, 9)) + list(range(50, 101, 9)), end_z=head.C.z - 0.11,
                     crown_el=60, under=-5, width=0.03, out=0.15, flick=0.012)
    locks += fringe(head, rng, count=12, span=(-55, 55), part=0, down=-4, width=0.026, sweep=10, flick=0.01)
    t, G, A = tail(head, rng, to, 14, 0.2, lift=1.4, width=0.032, out=0.25, flick=0.02)
    return locks + t, [torus(G + A * 0.004, A, 0.014, 0.005)]


def long_ponytail(head, rng):
    """hair_5: long messy high ponytail with loose long strands by her face."""
    to = (180, 40)
    locks = gathered(head, rng, to, range(0, 360, 11), width=0.028)
    locks += gathered(head, rng, to, range(6, 360, 24), width=0.024, layer=0.004)
    t, G, A = tail(head, rng, to, 16, 0.36, lift=1.0, width=0.03, out=0.12, flick=0.015, wave=0.12)
    locks += t
    for side in (-1, 1):
        for az, end in ((55, 0.26), (70, 0.32)):
            path = over(head, side * (az - 25), 50, side * az, 0, 0.008, 0.012, 12)
            path = fall(head, path, end, n=26, out=0.05, rng=rng, sway=Vector((side * 0.06, 0.03, 0)))
            locks.append(lock(path, 0.018, 0.4, rng=rng, flick=0.012, head=head))
    locks += fringe(head, rng, count=5, span=(-30, 25), part=-5, down=4, width=0.018, sweep=12, flick=0.01)
    return locks, [torus(G + A * 0.004, A, 0.012, 0.0045)]


BUILDERS = {"half_up": half_up, "bun": bun_style, "bob_braid": bob_braid, "ponytail": ponytail,
            "long_ponytail": long_ponytail}


def main():
    a = args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    enable("vrm")
    bpy.ops.import_scene.vrm(filepath=a.src)
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    arm.data.pose_position = "REST"
    bpy.context.view_layer.update()
    face = next(o for o in meshes if o.name.lower().startswith("face"))
    body = next(o for o in meshes if o.name.lower().startswith("body"))
    hair_objs = [o for o in meshes if "hair" in o.name.lower() or "phone" in o.name.lower()]
    head = Head(face, body, [m.name if m else "" for m in face.data.materials])
    mat = bpy.data.materials.new("Sanae_StyleHair")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.014, 0.012, 0.012, 1)
    bsdf.inputs["Roughness"].default_value = 0.45
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    only = [s for s in a.only.split(",") if s] or list(STYLES)
    for o in hair_objs:
        o.hide_render = True
    for name in only:
        rng = random.Random(sum(map(ord, name)))
        locks, extra = BUILDERS[name](head, rng)
        parts = [cap(head), build_mesh(name, locks, head)] + extra
        for o in bpy.context.selected_objects:
            o.select_set(False)
        for p in parts:
            p.select_set(True)
            p.data.materials.append(mat)
        bpy.context.view_layer.objects.active = parts[1]
        bpy.ops.object.join()
        style = bpy.context.view_layer.objects.active
        style.name = f"Style_{name}"
        print(name, "locks", len(locks), "faces", len(style.data.polygons), flush=True)
        for o in bpy.context.selected_objects:
            o.select_set(False)
        style.select_set(True)
        bpy.ops.export_scene.gltf(filepath=str(out / f"{name}.glb"), use_selection=True, export_format="GLB",
                                  export_skins=False, export_morph=False, export_animations=False, export_yup=True)
        if a.render:
            preview(head, style, Path(a.render).resolve(), name)
        style.hide_render = True


_cams = {}


def preview(head, style, out, name):
    scene = bpy.context.scene
    if not _cams:
        scene.render.engine = "CYCLES"
        scene.cycles.samples = 48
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
        at = head.C - head.U * 0.12
        bpy.ops.object.light_add(type="AREA", location=at + head.F * 1.2 + head.L * 0.8 + head.U * 0.6)
        key = bpy.context.object
        key.data.size, key.data.energy = 1.2, 120
        key.rotation_euler = (at - key.location).to_track_quat("-Z", "Y").to_euler()
        for view, ang in (("front", 25), ("back", 160)):
            cam = bpy.data.objects.new(view, bpy.data.cameras.new(view))
            bpy.context.collection.objects.link(cam)
            cam.data.lens = 60
            r = math.radians(ang)
            cam.location = at + (head.F * math.cos(r) + head.L * math.sin(r)) * 1.25 + head.U * 0.05
            cam.rotation_euler = (at - cam.location).to_track_quat("-Z", "Y").to_euler()
            _cams[view] = cam
        scene.render.resolution_x, scene.render.resolution_y = 520, 650
    out.mkdir(parents=True, exist_ok=True)
    style.hide_render = False
    for view, cam in _cams.items():
        scene.camera = cam
        scene.render.filepath = str(out / f"style_{name}_{view}.png")
        bpy.ops.render.render(write_still=True)
    print("rendered", name, flush=True)


main()
