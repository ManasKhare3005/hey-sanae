"""Sanae's wardrobe on Lily: every outfit and extra already fitted to Sanae, carried over to Lily's body.

    .venv/Scripts/python scripts/sanae3d/lily_wardrobe.py
    (after outfits_v2.py and lily_restyle.py; then: cd dashboard && npm run build)

In:  dashboard/public/avatar/sanae-v2.vrm        (Sanae + every "Outfit_" / "Extra_" mesh, fitted to her)
     dashboard/public/avatar/lily-sanae.base.vrm (Lily in Sanae's colours, lily_restyle.py)
Out: dashboard/public/avatar/lily-sanae.vrm       (gitignored like every model file)

Lily is hand-made (VRM 0.x, her own skeleton and proportions), so nothing matches Sanae by name or UV.
One body-to-body mapping moves every outfit:
  1. bones: each of Sanae's humanoid bone segments (head -> child) maps onto Lily's, stretched along the
     bone by the length ratio and around it by the girth ratio (median skin radius around each bone);
     a vertex follows its own skin weights (linear blend). Lily has no upperChest: a point that far up
     her chest stands in for it.
  2. skin correction: Sanae's skin, moved that way, still misses Lily's (different chest, hips, legs);
     how far it misses along its normal, smoothed, moves the clothes on top of it too.
  3. clothes poking into Lily's skin are pushed out (outfits_v2.push_out).
  4. weights come from Lily's own skin under the clothes (same body part only; skirts by height over hips
     and both legs), smoothed over the cloth, so the clothes bend exactly like she does.
Lily keeps her own skin (her body is complete under her clothes): of the outfits' skin parts only what's
painted on comes along (jeans, tights, socks; sheer tights in KEEP_SKIN: the whole legs), and the wardrobe
hides her own clothes (by material: clothes01B/02/01H, pantyhose, ...) while one is worn.
Hairstyles and the witch hat ride her head rigidly (scaled by skull width / height / depth) with their own
bone trees copied under her head bone and their springs as VRM 0.x bone groups.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from outfits_v2 import KEEP_SKIN, Model, push_out, world_matrices  # noqa: E402
from sanae.avatar.edition import read_glb, write_glb  # noqa: E402
from sanae.avatar.refine import buffers  # noqa: E402

AVATAR = ROOT / "dashboard" / "public" / "avatar"
SANAE = AVATAR / "sanae-v2.vrm"
BASE = AVATAR / "lily-sanae.base.vrm"
OUT = AVATAR / "lily-sanae.vrm"
FLIP = np.array([-1.0, 1, -1])            # VRM 0.x files face -Z; work in +Z like Sanae's VRM 1.0
GAP = 0.005

CHILD = {
    "hips": ["spine"], "spine": ["chest"], "chest": ["upperChest", "neck"], "upperChest": ["neck"], "neck": ["head"],
    **{f"{s}{b}": [f"{s}{c}"] for s in ("left", "right") for b, c in (
        ("Shoulder", "UpperArm"), ("UpperArm", "LowerArm"), ("LowerArm", "Hand"), ("Hand", "MiddleProximal"),
        ("UpperLeg", "LowerLeg"), ("LowerLeg", "Foot"), ("Foot", "Toes"))},
}
GROUP = {}
for s in ("left", "right"):
    for b in ("Shoulder", "UpperArm", "LowerArm", "Hand", "Thumb", "Index", "Middle", "Ring", "Little"):
        GROUP[s + b] = s + "_arm"
    for b in ("UpperLeg", "LowerLeg", "Foot", "Toes"):
        GROUP[s + b] = s + "_leg"


def group_of(bone: str) -> str:
    for k, v in GROUP.items():
        if bone.startswith(k):
            return v
    return "torso"


class Lily:
    def __init__(self, path: Path):
        self.g, blob = read_glb(path.read_bytes())
        g = self.g
        self.views = [blob[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]] for v in g["bufferViews"]]
        self.arr, _, self.add_acc = buffers(g, self.views)
        self.mesh_node = next(n for n in g["nodes"] if "mesh" in n and "skin" in n)
        prims = g["meshes"][self.mesh_node["mesh"]]["primitives"]
        a = prims[0]["attributes"]
        self.P = self.arr(a["POSITION"]).astype(float) * FLIP
        self.N = self.arr(a["NORMAL"]).astype(float) * FLIP
        self.J = self.arr(a["JOINTS_0"]).astype(int)
        self.W = self.arr(a["WEIGHTS_0"]).astype(float)
        self.W /= np.maximum(self.W.sum(1, keepdims=True), 1e-9)
        self.skin = self.mesh_node["skin"]
        self.joint_nodes = g["skins"][self.skin]["joints"]
        mat = {i: m["name"] for i, m in enumerate(g["materials"])}
        body = [p for p in prims if mat[p["material"]] == "body_mtoon"]
        self.skin_v = np.unique(np.concatenate([self.arr(p["indices"]).reshape(-1) for p in body]))
        wm = world_matrices(g)
        hum = {h["bone"]: h["node"] for h in g["extensions"]["VRM"]["humanoid"]["humanBones"]}
        self.hum = hum
        self.pos = {b: wm[n][:3, 3] * FLIP for b, n in hum.items()}
        node_bone = {n: b for b, n in hum.items()}
        parent = {c: i for i, nd in enumerate(g["nodes"]) for c in nd.get("children", [])}

        def bone_of(node):
            while node not in node_bone and node in parent:
                node = parent[node]
            return node_bone.get(node, "hips")
        self.joint_bone = [bone_of(n) for n in self.joint_nodes]


# VRM 1.0 renamed the thumb bones one step down the finger (0.x thumbProximal = 1.0 thumbMetacarpal...)
VRM1_TO_0 = {f"{s}Thumb{a}": f"{s}Thumb{b}" for s in ("left", "right")
             for a, b in (("Metacarpal", "Proximal"), ("Proximal", "Intermediate"))}


def sanae_bones(S: Model):
    hb = {VRM1_TO_0.get(b, b): v for b, v in S.g["extensions"]["VRMC_vrm"]["humanoid"]["humanBones"].items()}
    names = {S.g["nodes"][v["node"]]["name"]: b for b, v in hb.items()}
    pos = {b: S.bone[S.g["nodes"][v["node"]]["name"]][:3, 3] for b, v in hb.items()}

    def bone_of(name):
        while name not in names and name in S.parent:
            name = S.parent[name]
        return names.get(name, "hips")
    return pos, [bone_of(n) for n in S.joints]


def rot(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Smallest rotation taking unit vector a to b."""
    v, c = np.cross(a, b), float(np.dot(a, b))
    if c < -0.999:
        return -np.eye(3)
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k / (1 + c)


class Mapping:
    """Sanae's rest body -> Lily's rest body, per humanoid bone."""

    def __init__(self, S: Model, L: Lily):
        self.S, self.L = S, L
        sp, self.s_joint_bone = sanae_bones(S)
        lp = dict(L.pos)
        if "upperChest" in sp and "upperChest" not in lp:          # a stand-in up her chest
            a = np.linalg.norm(sp["upperChest"] - sp["chest"])
            b = np.linalg.norm(sp["neck"] - sp["upperChest"])
            lp["upperChest"] = lp["chest"] + a / (a + b) * (lp["neck"] - lp["chest"])
        self.sp, self.lp = sp, lp
        # head: up to the crown (skin top), so the head scales by its height
        s_head_top = sp["head"] + np.array([0, 0.16, 0])
        l_head_top = lp["head"] + np.array([0, 0.16, 0])
        self.seg = {}
        for b in sp:
            if b not in lp:
                continue
            kids = [c for c in CHILD.get(b, []) if c in sp and c in lp]
            if b == "head":
                ts, tl = s_head_top, l_head_top
            elif kids:
                ts, tl = sp[kids[0]], lp[kids[0]]
            else:
                ts = tl = None
            self.seg[b] = (ts, tl)
        self.girth = self._girths()
        self.R = {}
        for b, (ts, tl) in self.seg.items():
            if ts is None:
                continue
            us, ul = ts - sp[b], tl - lp[b]
            self.R[b] = rot(us / np.linalg.norm(us), ul / np.linalg.norm(ul))

    def _radii(self, P, J, W, joint_bone, pos, b, ts):
        dom = np.array([joint_bone[j] for j in J[np.arange(len(J)), np.argmax(W, 1)]])
        sel = dom == b
        if sel.sum() < 30 or ts is None:
            return None
        h, u = pos[b], ts - pos[b]
        ln = np.linalg.norm(u); u = u / ln
        d = P[sel] - h
        a = d @ u
        keep = (a > 0.15 * ln) & (a < 0.85 * ln)
        if keep.sum() < 20:
            return None
        return float(np.median(np.linalg.norm(d[keep] - np.outer(a[keep], u), axis=1)))

    def _girths(self):
        S, L = self.S, self.L
        sv = np.unique(S.skin_tris())
        out = {}
        for b, (ts, tl) in self.seg.items():
            rs = self._radii(S.P[sv], S.J[sv], S.W[sv], [self.s_joint_bone[j] for j in range(len(S.joints))], self.sp, b, ts)
            lj = L.J[L.skin_v]
            rl = self._radii(L.P[L.skin_v], lj, L.W[L.skin_v], L.joint_bone, self.lp, b, tl)
            out[b] = float(np.clip(rl / rs, 0.75, 1.35)) if rs and rl else 1.0
        return out

    def _up(self, b):
        """b's ancestors by humanoid structure (fingers -> hand, toes -> foot, upperChest -> chest...)."""
        for p, kids in CHILD.items():
            if b in kids:
                return [p] + self._up(p)
        side = "left" if b.startswith("left") else "right" if b.startswith("right") else ""
        if side and any(f in b for f in ("Thumb", "Index", "Middle", "Ring", "Little")):
            return [side + "Hand"] + self._up(side + "Hand")
        if b in ("leftEye", "rightEye", "jaw"):
            return ["head"] + self._up("head")
        return []

    def parent_rot(self, b):
        for p, kids in CHILD.items():
            if b in kids and p in self.R:
                return self.R[p], self.girth.get(p, 1.0)
        if b.startswith(("left", "right")):
            side = "left" if b.startswith("left") else "right"
            hand = side + "Hand"
            if hand in self.R:                                      # fingers ride the hand
                return self.R[hand], 1.0
        return self.R.get("head", np.eye(3)), 1.0

    def bone_point(self, b: str, p: np.ndarray) -> np.ndarray:
        if b not in self.seg:                       # a bone Lily lacks: ride the nearest one she has
            b = next((x for x in self._up(b) if x in self.seg), "hips")
        hs, hl = self.sp[b], self.lp[b]
        ts, tl = self.seg[b]
        if ts is None:
            R, g = self.parent_rot(b)
            return hl + (p - hs) @ R.T * g
        us = ts - hs; ls = np.linalg.norm(us); us = us / ls
        ul = tl - hl; ll = np.linalg.norm(ul); ul = ul / ll
        d = p - hs
        a = d @ us
        r = d - np.outer(a, us)
        return hl + np.outer(a * (ll / ls), ul) + (r @ self.R[b].T) * self.girth[b]

    def move(self, P: np.ndarray, J: np.ndarray, W: np.ndarray) -> np.ndarray:
        out = np.zeros_like(P)
        bones = np.array(self.s_joint_bone)[J]
        for b in np.unique(bones):
            w = (W * (bones == b)).sum(1)
            sel = w > 0
            out[sel] += w[sel, None] * self.bone_point(b, P[sel])
        return out


def painted(S: Model, s_mat: dict, tris: np.ndarray, uv: np.ndarray) -> np.ndarray:
    """The triangles of a skin primitive whose texture isn't bare skin (by chroma and brightness)."""
    img = np.asarray(S.image(s_mat["pbrMetallicRoughness"]["baseColorTexture"]["index"])).astype(float)[..., :3]
    h, w = img.shape[:2]
    T = tris.reshape(-1, 3)

    def px(u):
        return img[np.clip((u[..., 1] % 1) * h, 0, h - 1).astype(int), np.clip((u[..., 0] % 1) * w, 0, w - 1).astype(int)]
    pts = np.stack([uv[T].mean(1)] + [uv[T][:, i] * 0.7 + uv[T].mean(1) * 0.3 for i in range(3)], 1)   # centre + 3 inner points
    c = px(pts)                                                     # (tris, 4, 3)
    tone = np.median(c.reshape(-1, 3), 0)                           # most of a body texture is skin
    lum = c.mean(-1, keepdims=True) + 1e-3
    d = np.linalg.norm(c / lum - tone / tone.mean(), axis=-1)
    bright = lum[..., 0] / tone.mean()
    skin = (d < 0.12) & (bright > 0.55) & (bright < 1.4)
    keep = skin.sum(1) <= 1
    # close the gaps: sheer tights read as skin in places (spotty legs), so a triangle whose neighbours
    # mostly came along comes too, then lone kept specks drop out
    edges = {}
    for i, t in enumerate(T):
        for e in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            edges.setdefault((min(e), max(e)), []).append(i)
    nb = [[] for _ in T]
    for ts in edges.values():
        for x in ts:
            nb[x] += [y for y in ts if y != x]
    for _ in range(3):
        frac = np.array([keep[n].mean() if n else 0 for n in nb])
        keep = keep | (frac >= 0.5)
    frac = np.array([keep[n].mean() if n else 0 for n in nb])
    keep = keep & ~(frac == 0)
    return T[keep].reshape(-1)


class Transfer:
    def __init__(self):
        self.S = Model(SANAE)
        self.L = Lily(BASE)
        self.map = Mapping(self.S, self.L)
        S, L = self.S, self.L
        print("girth", {k: round(v, 2) for k, v in self.map.girth.items() if v != 1.0})
        # step 2: where Sanae's moved skin misses Lily's, along its normal
        self.s_sv = np.unique(S.skin_tris())
        Ps = self.map.move(S.P[self.s_sv], S.J[self.s_sv], S.W[self.s_sv])
        Ns = self.map.move(S.P[self.s_sv] + S.N[self.s_sv] * 0.01, S.J[self.s_sv], S.W[self.s_sv]) - Ps
        Ns /= np.maximum(np.linalg.norm(Ns, axis=1, keepdims=True), 1e-9)
        lt = cKDTree(L.P[L.skin_v])
        d, k = lt.query(Ps, 4)
        target = L.P[L.skin_v][k].mean(1)
        miss = ((target - Ps) * Ns).sum(1)
        miss = np.where(d[:, 0] < 0.06, np.clip(miss, -0.04, 0.04), 0)
        st = cKDTree(Ps)
        _, kk = st.query(Ps, 16)
        for _ in range(3):
            miss = 0.5 * miss + 0.5 * miss[kk].mean(1)
        self.Ps, self.fix = Ps, Ns * miss[:, None]
        self.s_tree = st
        self.l_tree = lt
        lsN = L.N[L.skin_v]
        self.l_skinP, self.l_skinN = L.P[L.skin_v], lsN / np.maximum(np.linalg.norm(lsN, axis=1, keepdims=True), 1e-9)
        lb = np.array([L.joint_bone[j] for j in L.J[L.skin_v, np.argmax(L.W[L.skin_v], 1)]])
        self.l_group = np.array([group_of(b) for b in lb])
        self.hips_y = self.map.lp["hips"][1]
        self.added = []

    def fit(self, P, N, J, W):
        S = self.S
        Pm = self.map.move(P, J, W)
        Nm = self.map.move(P + N * 0.01, J, W) - Pm
        Nm /= np.maximum(np.linalg.norm(Nm, axis=1, keepdims=True), 1e-9)
        d, k = self.s_tree.query(Pm, 8)
        w = 1 / np.maximum(d, 2e-3) ** 2
        w /= w.sum(1, keepdims=True)
        fade = np.clip(1 - (d[:, 0] - 0.05) / 0.10, 0, 1)
        Pm = Pm + (self.fix[k] * w[..., None]).sum(1) * fade[:, None]
        Pm = push_out(Pm, self.l_skinP, self.l_skinN, GAP)
        return Pm, Nm

    def weights(self, P, tris, J, W):
        """Lily's skin weights under each vertex (same body part), smoothed over the cloth."""
        L = self.L
        sb = np.array(self.map.s_joint_bone)[J[np.arange(len(J)), np.argmax(W, 1)]]
        grp = np.array([group_of(b) for b in sb])
        low = (P[:, 1] < self.hips_y + 0.03) & np.isin(grp, ["torso", "left_leg", "right_leg"])
        nj = len(L.joint_nodes)
        dense = np.zeros((len(P), nj))
        for kind in ("torso", "left_arm", "right_arm", "left_leg", "right_leg", "low"):
            sel = low if kind == "low" else (grp == kind) & ~low
            if not sel.any():
                continue
            cand = np.isin(self.l_group, ["torso", "left_leg", "right_leg"]) if kind == "low" else self.l_group == kind
            if kind == "torso":
                cand = cand | np.isin(self.l_group, ["left_arm", "right_arm"]) & False
            sy = np.array([1.0, 3.0 if kind == "low" else 1.0, 1.0])
            idx = np.where(cand)[0]
            tree = cKDTree(self.l_skinP[idx] * sy)
            d, k = tree.query(P[sel] * sy, 10)
            gw = np.exp(-((d - d[:, :1]) / 0.03) ** 2)
            gw /= gw.sum(1, keepdims=True)
            rows = np.where(sel)[0]
            src = L.skin_v[idx[k]]
            for c in range(10):
                for s in range(4):
                    np.add.at(dense, (rows, L.J[src[:, c], s]), gw[:, c] * L.W[src[:, c], s])
        # clothes don't follow fingers (cuffs stretched into blades between her wrist and finger bones)
        finger = np.array([any(f in b for f in ("Thumb", "Index", "Middle", "Ring", "Little")) for b in L.joint_bone])
        if finger.any():
            hand_of = {j: next((k for k, b2 in enumerate(L.joint_bone) if b2 == ("left" if L.joint_bone[j].startswith("left") else "right") + "Hand"), j)
                       for j in np.where(finger)[0]}
            for j, h in hand_of.items():
                dense[:, h] += dense[:, j]
                dense[:, j] = 0
        # smooth over the cloth
        nb = [[] for _ in range(len(P))]
        for a, b, c in tris.reshape(-1, 3):
            nb[a] += [b, c]; nb[b] += [a, c]; nb[c] += [a, b]
        for _ in range(4):
            nxt = dense.copy()
            for i, ns in enumerate(nb):
                if ns:
                    nxt[i] = 0.5 * dense[i] + 0.5 * dense[ns].mean(0)
            dense = nxt
        top = np.argsort(-dense, 1)[:, :4]
        tw = np.take_along_axis(dense, top, 1)
        tw /= np.maximum(tw.sum(1, keepdims=True), 1e-9)
        return top.astype(np.uint16), tw.astype(np.float32)

    # ---- materials / textures into Lily's file ----
    def texture(self, s_tex: int) -> int:
        S, g = self.S, self.L.g
        src = S.g["images"][S.g["textures"][s_tex]["source"]]
        data = S.views[src["bufferView"]]
        self.L.views.append(data)
        g["bufferViews"].append({"buffer": 0, "byteOffset": 0, "byteLength": len(data)})
        g["images"].append({"name": src.get("name", "wear"), "mimeType": "image/png", "bufferView": len(g["bufferViews"]) - 1})
        g["textures"].append({"sampler": g["textures"][0].get("sampler", 0), "source": len(g["images"]) - 1})
        return len(g["textures"]) - 1

    def material(self, name: str, s_mat: dict) -> int | None:
        g = self.L.g
        tex = s_mat.get("pbrMetallicRoughness", {}).get("baseColorTexture", {}).get("index")
        if tex is None:
            return None
        t = self.texture(tex)
        template = next(i for i, m in enumerate(g["materials"]) if m["name"] == "clothes01B_mtoon")
        m = json.loads(json.dumps(g["materials"][template]))
        m["name"] = name
        m["pbrMetallicRoughness"]["baseColorTexture"]["index"] = t
        alpha = s_mat.get("alphaMode", "OPAQUE")
        m["alphaMode"] = alpha
        if alpha == "MASK":
            m["alphaCutoff"] = s_mat.get("alphaCutoff", 0.5)
        m["doubleSided"] = bool(s_mat.get("doubleSided", False))
        mp_all = g["extensions"]["VRM"]["materialProperties"]
        mp = json.loads(json.dumps(next(p for p in mp_all if p["name"] == "clothes01B_mtoon")))
        mp["name"] = name
        mp["textureProperties"] = {"_MainTex": t, "_ShadeTexture": t}
        mp["vectorProperties"]["_ShadeColor"] = [0.86, 0.84, 0.86, 1]
        fp = mp["floatProperties"]
        fp["_CullMode"] = 0 if m["doubleSided"] else 2
        if alpha == "MASK":
            fp["_BlendMode"], fp["_Cutoff"] = 1, m["alphaCutoff"]
            mp["keywordMap"] = {**mp.get("keywordMap", {}), "_ALPHATEST_ON": True}
            mp["tagMap"] = {"RenderType": "TransparentCutout"}
            mp["renderQueue"] = 2450
        g["materials"].append(m)
        mp_all.append(mp)                     # VRM 0.x pairs materialProperties with materials by index
        return len(g["materials"]) - 1

    def wear(self, node: dict):
        S, L, g = self.S, self.L, self.L.g
        name = node["name"]
        mesh = S.g["meshes"][node["mesh"]]
        prims = []
        for p in mesh["primitives"]:
            s_mat = S.g["materials"][p["material"]]
            a = p["attributes"]
            P = S.arr(a["POSITION"]).astype(float) * S.flip
            N = S.arr(a["NORMAL"]).astype(float) * S.flip
            J = S.arr(a["JOINTS_0"]).astype(int)
            W = S.arr(a["WEIGHTS_0"]).astype(float)
            W /= np.maximum(W.sum(1, keepdims=True), 1e-9)
            tris = S.arr(p["indices"]).reshape(-1).astype(int)
            if "_Body_SKIN" in s_mat["name"]:
                # Lily keeps her own skin; only what's painted on the outfit's skin comes along (jeans,
                # tights, socks: VRoid outfits paint legwear on the body texture)
                if name.split("_", 1)[1] in KEEP_SKIN:   # sheer tights: the whole legs (below her hips) come along
                    T3 = tris.reshape(-1, 3)
                    tris = T3[P[T3].mean(1)[:, 1] < self.map.sp["hips"][1] - 0.02].reshape(-1)
                else:
                    tris = painted(S, s_mat, tris, S.arr(a["TEXCOORD_0"]).astype(float))
                if not len(tris):
                    continue
            Pl, Nl = self.fit(P, N, J, W)
            J4, W4 = self.weights(Pl, tris, J, W)
            mat = self.material(f"{s_mat['name']}_lily", s_mat)
            if mat is None:
                continue
            Pf = (Pl * FLIP).astype(np.float32)
            prim = {"attributes": {
                "POSITION": L.add_acc(Pf, "VEC3", 5126),
                "NORMAL": L.add_acc((Nl * FLIP).astype(np.float32), "VEC3", 5126),
                "TEXCOORD_0": L.add_acc(S.arr(a["TEXCOORD_0"]).astype(np.float32), "VEC2", 5126),
                "JOINTS_0": L.add_acc(J4, "VEC4", 5123),
                "WEIGHTS_0": L.add_acc(W4, "VEC4", 5126)},
                "indices": L.add_acc(tris.astype(np.uint32), "SCALAR", 5125), "material": mat, "mode": 4}
            acc = g["accessors"][prim["attributes"]["POSITION"]]
            acc["min"], acc["max"] = Pf.min(0).tolist(), Pf.max(0).tolist()
            prims.append(prim)
        if not prims:
            return
        g["meshes"].append({"name": f"Mesh_{name}", "primitives": prims})
        g["nodes"].append({"name": name, "mesh": len(g["meshes"]) - 1, "skin": L.skin})
        g["scenes"][g.get("scene", 0)]["nodes"].append(len(g["nodes"]) - 1)
        self.added.append(name)
        print(f"{name}: {len(prims)} parts")

    # ---- hairstyles (and the witch hat): rigid on her head, scaled by face width, with their own bones ----
    def head_scale(self) -> np.ndarray:
        """Per-axis scale from Sanae's skull to Lily's (her face is narrower but her skull isn't: hair
        scaled by face width left her scalp showing). Width/depth of the upper skull, height to the crown."""
        S, L = self.S, self.L
        fn = next(n for n in S.g["nodes"] if n.get("name") == "Face" and "mesh" in n)
        fp = S.g["meshes"][fn["mesh"]]["primitives"]
        P = S.arr(fp[0]["attributes"]["POSITION"]).astype(float)
        sk = np.unique(np.concatenate([S.arr(q["indices"]).reshape(-1) for q in fp
                                       if "SKIN" in S.g["materials"][q["material"]]["name"]]))
        lp = [q for q in L.g["meshes"][L.mesh_node["mesh"]]["primitives"] if L.g["materials"][q["material"]]["name"] == "face_mtoon"]
        lv = np.unique(L.arr(lp[0]["indices"]).reshape(-1))

        def skull(Q, h):
            top = Q[:, 1].max() - h[1]
            up = Q[Q[:, 1] > h[1] + 0.6 * top]
            return np.array([np.ptp(up[:, 0]), top, np.ptp(Q[:, 2])])
        k = skull(L.P[lv], self.map.lp["head"]) / skull(P[sk], self.map.sp["head"])
        return np.clip(k, 0.85, 1.2) * 1.02             # a hair's breadth bigger: no scalp peeking through

    def hair(self, node: dict):
        S, L, g = self.S, self.L, self.L.g
        name = node["name"]
        k = self.head_scale()
        s_head = S.bone["J_Bip_C_Head"][:3, 3]
        l_head = self.map.lp["head"]
        to_l = lambda p: l_head + k * (p - s_head)                      # noqa: E731
        wmL = world_matrices(g)
        head = L.hum["head"]
        F = np.diag(list(FLIP) + [1])
        # copy the style's bone trees (Bone_<style>_*) under her head
        sk = S.g["skins"][node["skin"]]
        js = sk["joints"]
        sname = {i: n["name"] for i, n in enumerate(S.g["nodes"])}
        s_parent = {c: i for i, n in enumerate(S.g["nodes"]) for c in n.get("children", [])}
        style = name.split("_", 1)[1]
        mine = lambda i: sname.get(i, "").startswith(f"Bone_{style}_")  # noqa: E731
        tops = [i for i, n in enumerate(S.g["nodes"]) if mine(i) and not mine(s_parent.get(i, -1))]
        new = {}
        world_file = {}

        def copy(i, parent_new, parent_world):
            w = to_l(S.bone[sname[i]][:3, 3])                         # work space
            wf = w * FLIP                                             # file space
            local = np.linalg.inv(parent_world) @ np.r_[wf, 1]
            g["nodes"].append({"name": sname[i], "translation": local[:3].tolist()})
            ni = len(g["nodes"]) - 1
            g["nodes"][parent_new].setdefault("children", []).append(ni)
            new[i] = ni
            mw = parent_world @ np.array([[1, 0, 0, local[0]], [0, 1, 0, local[1]], [0, 0, 1, local[2]], [0, 0, 0, 1]])
            world_file[ni] = mw
            for c in S.g["nodes"][i].get("children", []):
                if mine(c):
                    copy(c, ni, mw)
        for t in tops:
            copy(t, head, wmL[head])
        world_file[head] = wmL[head]
        # a skin of her head + these bones
        joints = [head] + [new[j] for j in js if j in new]
        slot = {j: (joints.index(new[j]) if j in new else 0) for j in range(len(js))}
        ibm = np.stack([np.linalg.inv(world_file[n]).T for n in joints]).astype(np.float32).reshape(-1, 16)
        g["skins"].append({"joints": joints, "inverseBindMatrices": L.add_acc(ibm, "MAT4", 5126), "skeleton": head})
        skin_i = len(g["skins"]) - 1
        prims = []
        for q in S.g["meshes"][node["mesh"]]["primitives"]:
            a = q["attributes"]
            P = S.arr(a["POSITION"]).astype(float)
            N = S.arr(a["NORMAL"]).astype(float)
            J = S.arr(a["JOINTS_0"]).astype(int)
            W = S.arr(a["WEIGHTS_0"]).astype(float)
            J2 = np.vectorize(lambda j: slot.get(int(j), 0))(J).astype(np.uint16)
            mat = self.material(f"{S.g['materials'][q['material']]['name']}_lily", S.g["materials"][q["material"]])
            if mat is None:
                continue
            if g["materials"][mat]["alphaMode"] == "BLEND":            # (hair cards) cut out like hers
                g["materials"][mat]["alphaMode"] = "MASK"
            Pf = (to_l(P) * FLIP).astype(np.float32)
            prim = {"attributes": {
                "POSITION": L.add_acc(Pf, "VEC3", 5126),
                "NORMAL": L.add_acc((N * FLIP).astype(np.float32), "VEC3", 5126),
                "TEXCOORD_0": L.add_acc(S.arr(a["TEXCOORD_0"]).astype(np.float32), "VEC2", 5126),
                "JOINTS_0": L.add_acc(J2, "VEC4", 5123),
                "WEIGHTS_0": L.add_acc(W.astype(np.float32), "VEC4", 5126)},
                "indices": L.add_acc(S.arr(q["indices"]).reshape(-1).astype(np.uint32), "SCALAR", 5125),
                "material": mat, "mode": 4}
            acc = g["accessors"][prim["attributes"]["POSITION"]]
            acc["min"], acc["max"] = Pf.min(0).tolist(), Pf.max(0).tolist()
            prims.append(prim)
        g["meshes"].append({"name": f"Mesh_{style}", "primitives": prims})
        g["nodes"].append({"name": name, "mesh": len(g["meshes"]) - 1, "skin": skin_i})
        g["scenes"][g.get("scene", 0)]["nodes"].append(len(g["nodes"]) - 1)
        # springs -> VRM 0.x bone groups (one per chain root; her hair's collider groups)
        sa = g["extensions"]["VRM"]["secondaryAnimation"]
        cg = sa["boneGroups"][0]["colliderGroups"] if sa["boneGroups"] else []
        roots = set()
        for sp in S.g["extensions"]["VRMC_springBone"]["springs"]:
            j0 = sp["joints"][0]
            if sp.get("name") != name and not mine(j0["node"]):
                continue
            r = new.get(j0["node"])
            if r is None or r in roots:
                continue
            roots.add(r)
            gd = j0.get("gravityDir", [0, -1, 0])
            sa["boneGroups"].append({"comment": name, "stiffiness": j0.get("stiffness", 1.0), "gravityPower": j0.get("gravityPower", 0),
                                     "gravityDir": {"x": -gd[0], "y": gd[1], "z": -gd[2]}, "dragForce": j0.get("dragForce", 0.4),
                                     "center": -1, "hitRadius": j0.get("hitRadius", 0.02) * float(k.mean()), "bones": [r], "colliderGroups": cg})
        self.added.append(name)
        print(f"{name}: {len(prims)} parts, {len(new)} bones, {len(roots)} springs, head x{np.round(k, 3)}")

    def save(self):
        OUT.write_bytes(write_glb(self.L.g, self.L.views))


def main():
    only = set(sys.argv[1:])
    t = Transfer()
    for nd in t.S.g["nodes"]:
        nm = nd.get("name", "")
        if "mesh" in nd and nm.startswith(("Outfit_", "Extra_")) and (not only or nm.split("_", 1)[1] in only):
            if nm == "Extra_witch_hat":
                t.hair(nd)                    # built like a hairstyle (its own bones)
            else:
                t.wear(nd)
        elif "mesh" in nd and nm.startswith("Hairstyle_") and (not only or nm.split("_", 1)[1] in only):
            t.hair(nd)
    t.save()
    print("wrote", OUT, round(OUT.stat().st_size / 1e6, 1), "MB:", len(t.added), "items")


if __name__ == "__main__":
    main()
