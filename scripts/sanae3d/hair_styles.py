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
import json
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
        self.volume = 1.0       # how much the hair stands off her scalp (per style)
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

    def vol(self, d):
        """How far the hair stands off her scalp here: full on top, thin at the hairline (real hair has
        volume; skin-tight locks looked painted on)."""
        az = math.degrees(math.atan2(d.dot(self.L), d.dot(self.F)))
        el = math.degrees(math.asin(max(-1.0, min(1.0, d.dot(self.U)))))
        t = max(0.0, min(1.0, (el - self.hairline(az)) / 40))
        return self.volume * (0.003 + 0.019 * t ** 0.6)

    def at(self, az, el, off=0.004, v=1.0):
        d = self.dir(az, el)
        return self.C + d * (self.radius(d) + self.vol(d) * v + off)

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
        r = head.radius(d) + head.vol(d) + off0 + (off1 - off0) * t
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


def lock(path, width, thick=0.35, tip=0.04, bulge=0.25, rng=None, flick=0.0, head=None, root=0.0):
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
        if root and t < root:       # roots lie flat and narrow at the hairline (no rolled band)
            f *= 0.35 + 0.65 * math.sin(0.5 * math.pi * t / root)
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
            verts.append(head.at(az, el, off, v=0.7))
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
        path = over(head, az + rng.uniform(-3, 3), e0, to[0] + rng.uniform(-9, 9), to[1] + rng.uniform(-6, 6),
                    0.006 + layer, 0.016 + layer, 16)
        # a soft rise in the middle (hair pulled back has volume, it isn't painted on)
        for i, p in enumerate(path):
            s = math.sin(math.pi * i / (len(path) - 1))
            path[i] = p + (p - head.C).normalized() * (0.006 * s)
        res.append(lock(path, width * rng.uniform(0.7, 1.3), 0.32, tip=0.3, bulge=0.2, rng=rng, root=0.35))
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


def braid(head, rng, at, length, width=0.016, twists=5.5, off=0.012):
    """A three-strand braid hanging from `at`, ending in a small tuft."""
    S = head.at(*at, off=off)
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
    """hair_1: long full messy hair down, the top section pulled into a small spiky knot at the back."""
    head.volume = 1.1
    locks = falling(head, rng, sides(50, 7), end_z=head.C.z - 0.30, width=0.046, out=0.12)
    locks += falling(head, rng, [a + 3.5 for a in sides(46, 11)], end_z=head.C.z - 0.24, width=0.042,
                     out=0.14, layer=0.007, flick=0.01)
    for side in (-1, 1):            # face-framing pieces from the part
        for az, end in ((50, 0.20), (58, 0.26)):
            path = over(head, side * 8, 70, side * az, -4, 0.008, 0.014, 14)
            path = fall(head, path, end, n=20, out=0.14, rng=rng, sway=Vector((0, 0, 0)))
            locks.append(lock(path, 0.036, 0.3, rng=rng, flick=0.012, head=head))
    locks += gathered(head, rng, (180, 46), range(-75, 76, 10), width=0.036, layer=0.011)
    knot, G, A = tail(head, rng, (180, 46), 16, 0.085, lift=2.2, spread=0.03, width=0.03, out=0.35,
                      flick=0.02, ease=0.07)
    locks += knot
    return locks, [torus(G + A * 0.004, A, 0.016, 0.005)]


def bun_style(head, rng):
    """hair_2: big messy bun on top, hair pulled up, long tendrils by her face."""
    head.volume = 0.65
    to = (180, 70)
    locks = gathered(head, rng, to, range(0, 360, 8), width=0.04)
    locks += gathered(head, rng, to, range(4, 360, 16), width=0.034, layer=0.006)
    b, G, A = bun(head, rng, to, R=0.05, count=20, width=0.042)
    locks += b
    spikes, _, _ = tail(head, rng, (180, 74), 7, 0.05, lift=2.5, spread=0.03, width=0.026, out=0.4, flick=0.02,
                        ease=0.05)
    locks += spikes
    for side in (-1, 1):
        for az, end in ((60, 0.24), (74, 0.30), (90, 0.22)):
            path = over(head, side * (az - 12), 34, side * az, -5, 0.008, 0.013, 10)
            path = fall(head, path, end, n=22, out=0.06, rng=rng, sway=Vector((side * 0.05, 0, 0)))
            locks.append(lock(path, 0.024, 0.35, rng=rng, flick=0.012, head=head))
    locks += fringe(head, rng, count=7, span=(-38, 32), part=-10, down=8, width=0.028, sweep=14)
    return locks, []


def bob_braid(head, rng):
    """hair_3: full chin-length bob, ends turned under, heavy side fringe, a small braid at the back."""
    head.volume = 1.3
    locks = falling(head, rng, sides(38, 7), end_z=head.C.z - 0.135, width=0.052, out=0.22, curl=0.4,
                    flick=0.0, jitter=0.5)
    locks += falling(head, rng, [a + 3.5 for a in sides(44, 12)], end_z=head.C.z - 0.115, width=0.046,
                     out=0.25, curl=0.35, flick=0.0, jitter=0.5, layer=0.007)
    locks += fringe(head, rng, count=14, span=(-60, 52), part=25, down=-3, width=0.036, sweep=22, flick=0.003)
    locks += braid(head, rng, (155, -12), 0.21, width=0.022, twists=7, off=0.05)    # on top of the bob, hanging below it
    return locks, []


def ponytail(head, rng):
    """hair_4: high full ponytail, short spiky layers at the sides, heavy spiky fringe."""
    head.volume = 0.85
    to = (180, 52)
    locks = gathered(head, rng, to, range(55, 306, 8), width=0.038)
    locks += gathered(head, rng, to, range(59, 302, 16), width=0.032, layer=0.006)
    locks += falling(head, rng, list(range(-112, -40, 7)) + list(range(42, 113, 7)), end_z=head.C.z - 0.12,
                     crown_el=62, under=-5, width=0.04, out=0.2, flick=0.016)
    locks += fringe(head, rng, count=15, span=(-60, 60), part=0, down=-2, width=0.034, sweep=12, flick=0.012)
    t, G, A = tail(head, rng, to, 30, 0.25, lift=1.5, spread=0.055, width=0.04, out=0.35, flick=0.025, ease=0.22)
    return locks + t, [torus(G + A * 0.004, A, 0.02, 0.006)]


def long_ponytail(head, rng):
    """hair_5: long full messy high ponytail with loose long strands by her face."""
    head.volume = 0.75
    to = (180, 42)
    locks = gathered(head, rng, to, range(0, 360, 8), width=0.036)
    locks += gathered(head, rng, to, range(4, 360, 16), width=0.03, layer=0.006)
    t, G, A = tail(head, rng, to, 30, 0.42, lift=0.8, spread=0.045, width=0.038, out=0.16, flick=0.02, wave=0.15,
                   ease=0.32)
    locks += t
    for side in (-1, 1):
        for az, end in ((52, 0.26), (66, 0.34)):
            path = over(head, side * (az - 25), 50, side * az, 0, 0.008, 0.013, 12)
            path = fall(head, path, end, n=26, out=0.06, rng=rng, sway=Vector((side * 0.06, 0.03, 0)))
            locks.append(lock(path, 0.024, 0.35, rng=rng, flick=0.014, head=head))
    locks += fringe(head, rng, count=6, span=(-32, 26), part=-5, down=4, width=0.026, sweep=12, flick=0.01)
    return locks, [torus(G + A * 0.004, A, 0.018, 0.006)]


BUILDERS = {"half_up": half_up, "bun": bun_style, "bob_braid": bob_braid, "ponytail": ponytail,
            "long_ponytail": long_ponytail}


def phones_lift(style, pv, H, head, gap=0.003, most=1.2):
    """How much her headphones grow (about her head bone) so the band rides on top of this style's hair
    instead of inside it: full hair in front of a buried band hid it from the front."""
    tree = bvh_of(style)
    need = 1.0
    for p in pv:
        if p.z < head.C.z + 0.03:                 # the band (and the cat ears on it), not the cups
            continue
        d = (p - H).normalized()
        far, start = None, H
        while True:                               # the outermost hair along the line
            hit = tree.ray_cast(start, d, 0.4)
            if hit[0] is None:
                break
            far, start = hit[0], hit[0] + d * 1e-4
        if far is not None:
            need = max(need, ((far - H).length + gap) / (p - H).length)
    return min(need, most)


def under_phones(ob, phones, centre, depth=0.004, rounds=8):
    """Her headphones sit ON her hair: wherever the line from her head centre to a hair point passes
    through them, the point is pulled in under them (a full style otherwise swallowed the band; only the
    cat ears poked out). The pull is spread along each lock so it bends under the band instead of
    getting a step."""
    if phones is None:
        return 0
    me = ob.data
    vs = me.vertices
    pull = [0.0] * len(vs)
    for i, v in enumerate(vs):
        d = v.co - centre
        dist = d.length
        hit = phones.ray_cast(centre, d.normalized(), dist)
        if hit[0] is not None:
            pull[i] = dist - ((hit[0] - centre).length - depth)
    nbr = [[] for _ in vs]
    for e in me.edges:
        a, b = e.vertices
        nbr[a].append(b)
        nbr[b].append(a)
    for _ in range(rounds):         # spread (keeping every full pull) so locks bend smoothly into the dent
        pull = [max(p, 0.7 * max((pull[j] for j in nbr[i]), default=0.0)) for i, p in enumerate(pull)]
    moved = 0
    for v, p in zip(vs, pull):
        if p > 1e-5:
            d = v.co - centre
            v.co = centre + d.normalized() * max(0.02, d.length - p)
            moved += 1
    me.update()
    return moved


def soft_normals(ob, head, keep=0.4):
    """Game-hair trick: bend every lock's normals toward a smooth shape round her head (a sphere on top,
    a vertical capsule for hanging hair), so light falls over the hair as one soft mass (like the smooth
    style) instead of breaking into dark tubes; `keep` of each lock's own normal leaves the grooves."""
    me = ob.data
    mw = ob.matrix_world
    out = []
    for v in me.vertices:
        p = mw @ v.co
        axis = head.C.copy()
        axis.z = min(head.C.z, max(head.C.z - 0.5, p.z))      # nearest point on the line down from her head
        proxy = (p - axis)
        proxy = proxy.normalized() if proxy.length > 1e-6 else head.U
        n = (mw.to_3x3() @ v.normal).normalized()
        if n.dot(proxy) < 0:                                   # the inner side of a lock keeps facing in
            out.append(tuple(n))
            continue
        out.append(tuple((n * keep + proxy * (1 - keep)).normalized()))
    me.normals_split_custom_set_from_vertices(out)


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
    hair_objs = [o for o in meshes if "hair" in o.name.lower()]          # her headphones stay in the previews
    head = Head(face, body, [m.name if m else "" for m in face.data.materials])
    phone = next((o for o in meshes if "phone" in o.name.lower()), None)
    pv, pf, H = [], [], None
    if phone:       # parented to her head bone: work in world space like the hair
        dg = bpy.context.evaluated_depsgraph_get()
        ev = phone.evaluated_get(dg)
        me = ev.to_mesh()
        mw = phone.matrix_world
        pv, pf, H = [mw @ v.co for v in me.vertices], [tuple(p.vertices) for p in me.polygons], mw.translation.copy()
        ev.to_mesh_clear()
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
        lift = phones_lift(style, pv, H, head) if phone else 1.0
        phones = BVHTree.FromPolygons([H + (p - H) * lift for p in pv], pf) if phone else None
        (out / f"{name}.json").write_text(json.dumps({"phones": round(lift, 4)}))
        print(name, "headphones lifted", round(lift, 3), "pressed under them", under_phones(style, phones, head.C),
              flush=True)
        soft_normals(style, head)
        print(name, "locks", len(locks), "faces", len(style.data.polygons), flush=True)
        for o in bpy.context.selected_objects:
            o.select_set(False)
        style.select_set(True)
        bpy.ops.export_scene.gltf(filepath=str(out / f"{name}.glb"), use_selection=True, export_format="GLB",
                                  export_skins=False, export_morph=False, export_animations=False, export_yup=True)
        if a.render:
            if phone:
                phone.scale = (lift, lift, lift)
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
