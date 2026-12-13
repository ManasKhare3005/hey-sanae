r"""Her body animations (walk, sit, lie down, lean on the sill...) from Quaternius' Universal Animation
Library (CC0, the free "Standard" parts of UAL 1 and 2, downloaded into data/anim-src/) retargeted to
VRM humanoid bones -> dashboard/public/anims/<name>.json, played by dashboard/src/avatar/motion.ts.

    .venv\Scripts\python scripts\sanae3d\anims.py

Retargeting works in world space, so the two skeletons' bone axes never matter: for every source bone,
W_t = its world rotation in the library's T-pose (clip A_TPose) and W_a = its world rotation in a frame;
D = W_a * inverse(W_t) is how that bone turned away from the T-pose in the world. VRM normalized bones
rest in a T-pose with world-aligned axes, so their local rotation is inverse(D_parent) * D.
The library faces +Z; the page's poses are written for VRM 0.x bones (facing -Z) and main.ts mirrors them
for her VRM 1.0 model, so clips are stored the same way: q -> (-x, y, -z, w), hips x/z flipped.
Hips positions are stored relative to the T-pose hips height (multiply by her hips height on the page).
Walk speed (m/s at the library's size, also relative to hips height) is measured from the root-motion
copy, so her feet don't slide when the page moves her along a path.
"""
import json
import struct
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "data" / "anim-src"
OUT = ROOT / "dashboard" / "public" / "anims"
FPS = 30

LIB = {
    1: SRC / "universal-animation-library" / "Universal Animation Library[Standard]" / "Unreal-Godot" / "UAL1_Standard{rm}.glb",
    2: SRC / "universal-animation-library-2" / "Universal Animation Library 2[Standard]" / "Unreal-Godot" / "UAL2_Standard{rm}.glb",
}
# our name -> (library, clip, loops)
CLIPS = {
    "idle": (1, "Idle_Loop", True),
    "idle_talk": (1, "Idle_Talking_Loop", True),
    "walk": (1, "Walk_Loop", True),
    "walk_formal": (1, "Walk_Formal_Loop", True),
    "sit_down": (1, "Sitting_Enter", False),
    "sit_idle": (1, "Sitting_Idle_Loop", True),
    "sit_talk": (1, "Sitting_Talking_Loop", True),
    "sit_up": (1, "Sitting_Exit", False),
    "interact": (1, "Interact", False),
    "pick_up": (1, "PickUp_Table", False),
    "kneel": (1, "Fixing_Kneeling", False),
    "lie_to_idle": (2, "LayToIdle", False),
    "fold_arms": (2, "Idle_FoldArms_Loop", True),
    "rail": (2, "Idle_Rail_Loop", True),
    "rail_call": (2, "Idle_Rail_Call", False),
    "yes": (2, "Yes", False),
    "no": (2, "Idle_No_Loop", True),
    "drink": (2, "Consume", False),
    "phone": (2, "Idle_TalkingPhone_Loop", True),
}
BONES = {
    "pelvis": "hips", "spine_01": "spine", "spine_02": "chest", "spine_03": "upperChest", "neck_01": "neck", "Head": "head",
}
for s, side in (("l", "left"), ("r", "right")):
    BONES.update({
        f"clavicle_{s}": f"{side}Shoulder", f"upperarm_{s}": f"{side}UpperArm", f"lowerarm_{s}": f"{side}LowerArm",
        f"hand_{s}": f"{side}Hand", f"thigh_{s}": f"{side}UpperLeg", f"calf_{s}": f"{side}LowerLeg",
        f"foot_{s}": f"{side}Foot", f"ball_{s}": f"{side}Toes",
        f"thumb_01_{s}": f"{side}ThumbMetacarpal", f"thumb_02_{s}": f"{side}ThumbProximal", f"thumb_03_{s}": f"{side}ThumbDistal",
    })
    for fng, vf in (("index", "Index"), ("middle", "Middle"), ("ring", "Ring"), ("pinky", "Little")):
        BONES.update({f"{fng}_01_{s}": f"{side}{vf}Proximal", f"{fng}_02_{s}": f"{side}{vf}Intermediate",
                      f"{fng}_03_{s}": f"{side}{vf}Distal"})


# ---------- quaternions (x, y, z, w) ----------

def qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz])


def qinv(q):
    return np.array([-q[0], -q[1], -q[2], q[3]]) / np.dot(q, q)


def qrot(q, v):
    return qmul(qmul(q, np.array([*v, 0.0])), qinv(q))[:3]


def nlerp(a, b, t):
    if np.dot(a, b) < 0:
        b = -b
    q = a * (1 - t) + b * t
    return q / np.linalg.norm(q)


# ---------- glTF ----------

class Glb:
    def __init__(self, path: Path):
        data = path.read_bytes()
        n = struct.unpack("<I", data[12:16])[0]
        self.g = json.loads(data[20:20 + n])
        self.bin = data[20 + n + 8:]
        self.nodes = self.g["nodes"]
        self.names = [nd.get("name", "") for nd in self.nodes]
        self.parent = {c: i for i, nd in enumerate(self.nodes) for c in nd.get("children", [])}

    def acc(self, i):
        a = self.g["accessors"][i]
        v = self.g["bufferViews"][a["bufferView"]]
        k = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[a["type"]]
        off = v.get("byteOffset", 0) + a.get("byteOffset", 0)
        return np.frombuffer(self.bin, np.float32, a["count"] * k, off).reshape(a["count"], k) if k > 1 else \
            np.frombuffer(self.bin, np.float32, a["count"], off)

    def clip(self, name):
        anim = next(a for a in self.g["animations"] if a["name"] == name)
        tracks = {}
        for ch in anim["channels"]:
            s = anim["samplers"][ch["sampler"]]
            tracks[(ch["target"]["node"], ch["target"]["path"])] = (self.acc(s["input"]), self.acc(s["output"]),
                                                                     s.get("interpolation", "LINEAR"))
        length = max(float(t[0][-1]) for t in tracks.values())
        return tracks, length

    def local(self, i, tracks, t):
        nd = self.nodes[i]
        trs = {"translation": np.array(nd.get("translation", [0, 0, 0]), float),
               "rotation": np.array(nd.get("rotation", [0, 0, 0, 1]), float)}
        for path in trs:
            tr = tracks.get((i, path))
            if tr is None:
                continue
            times, vals, interp = tr
            if t <= times[0]:
                trs[path] = vals[0].astype(float)
            elif t >= times[-1]:
                trs[path] = vals[-1].astype(float)
            else:
                k = int(np.searchsorted(times, t)) - 1
                u = 0.0 if interp == "STEP" else (t - times[k]) / (times[k + 1] - times[k])
                a, b = vals[k].astype(float), vals[k + 1].astype(float)
                trs[path] = nlerp(a, b, u) if path == "rotation" else a * (1 - u) + b * u
        return trs

    def world(self, tracks, t):
        """World rotation and position of every node at time t."""
        rot, pos = {}, {}

        def go(i):
            if i in rot:
                return
            trs = self.local(i, tracks, t)
            p = self.parent.get(i)
            if p is None:
                rot[i], pos[i] = trs["rotation"], trs["translation"]
                return
            go(p)
            rot[i] = qmul(rot[p], trs["rotation"])
            pos[i] = pos[p] + qrot(rot[p], trs["translation"])

        for i in range(len(self.nodes)):
            go(i)
        return rot, pos


def to_vrm0(q):
    return [round(float(-q[0]), 4), round(float(q[1]), 4), round(float(-q[2]), 4), round(float(q[3]), 4)]


def bake(lib: int, clip: str, loop: bool):
    glb = Glb(Path(str(LIB[lib]).format(rm="")))
    idx = {glb.names.index(s): v for s, v in BONES.items() if s in glb.names}
    # T-pose reference
    ttracks, _ = glb.clip("A_TPose")
    trot, tpos = glb.world(ttracks, 0.0)
    hips_i = glb.names.index("pelvis")
    hips_h = float(tpos[hips_i][1])
    # parent of each mapped bone among the mapped ones (VRM's chain)
    vparent = {}
    for i in idx:
        p = glb.parent.get(i)
        while p is not None and p not in idx:
            p = glb.parent.get(p)
        vparent[i] = p
    tracks, length = glb.clip(clip)
    n = max(2, int(round(length * FPS)) + 1)
    frames = {v: [] for v in idx.values()}
    hips = []
    for f in range(n):
        t = min(length, f / FPS)
        rot, pos = glb.world(tracks, t)
        delta = {i: qmul(rot[i], qinv(trot[i])) for i in idx}
        for i, v in idx.items():
            p = vparent[i]
            q = delta[i] if p is None else qmul(qinv(delta[p]), delta[i])
            frames[v].append(to_vrm0(q / np.linalg.norm(q)))
        hp = pos[hips_i]
        hips.append([round(float(-hp[0] / hips_h), 4), round(float(hp[1] / hips_h), 4), round(float(-hp[2] / hips_h), 4)])
    out = {"fps": FPS, "length": round(length, 3), "loop": loop, "frames": n, "bones": frames, "hips": hips,
           "source": f"Quaternius Universal Animation Library {lib} (CC0): {clip}"}
    # how far the root-motion copy travels (relative to hips height, per second): walking speed
    rm = Path(str(LIB[lib]).format(rm="_RM"))
    if rm.exists():
        g2 = Glb(rm)
        tr2, l2 = g2.clip(clip)
        h2 = g2.names.index("pelvis")
        a = g2.world(tr2, 0.0)[1][h2]
        b = g2.world(tr2, l2)[1][h2]
        d = float(np.hypot(b[0] - a[0], b[2] - a[2]))
        if d > 0.05:
            out["speed"] = round(d / l2 / hips_h, 4)
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (lib, clip, loop) in CLIPS.items():
        data = bake(lib, clip, loop)
        (OUT / f"{name}.json").write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        print(f"{name:12s} {data['length']:5.2f}s {data['frames']:4d} frames"
              + (f"  speed {data['speed']:.3f} hips/s" if "speed" in data else ""))
    (OUT / "LICENSE.txt").write_text("Animations retargeted from Quaternius' Universal Animation Library 1 and 2\n"
                                     "(https://quaternius.com), CC0 1.0 Public Domain Dedication.\n", encoding="utf-8")


if __name__ == "__main__":
    main()
