"""Outfits for Sanae's VRoid 1.0 model, borrowed from other VRoid models (VRoid Hub, alterations allowed).

    .venv/Scripts/python scripts/sanae3d/outfits_v2.py            # base + every outfit -> sanae-v2.vrm
    (then: cd dashboard && npm run build, and scripts/wardrobe_thumbs.py for the wardrobe's picture cards)

Each donor's clothes AND its body skin move onto Sanae (the donor deleted the skin its clothes hide, and
legwear such as tights is painted on the body texture, so the skin belongs to the outfit). Wearing an
outfit hides her own body mesh (skin + her jacket and pants) and shows "Outfit_<name>" instead.

Fitting: every vertex is carried by the donor's bones onto Sanae's bones (linear blend skinning with
donor rest -> Sanae rest per bone), then corrected by how her real skin differs: VRoid bodies share one
UV layout, so body vertices that match hers by UV tell exactly where her skin is, and that correction
spreads to nearby clothing. Clothes poking into her skin are pushed out. The donor's skin texture is
recoloured to her skin tone (legwear and underwear keep their colours).

Extras (worn on top of any outfit): "Extra_<name>" nodes, e.g. the cat ears and the witch hat.
Hairstyles: "Hairstyle_<name>" nodes, a donor's Hair mesh fitted to her head (scaled by face width) with its
own hair bones (new nodes under her head) and their springs, recoloured to her hair.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from sanae.avatar.edition import png, read_glb, write_glb  # noqa: E402
from sanae.avatar.refine import buffers  # noqa: E402

AVATAR = ROOT / "dashboard" / "public" / "avatar"
BASE = AVATAR / "sanae-v2.base.vrm"
OUT = AVATAR / "sanae-v2.vrm"
DONORS = ROOT / "data" / "avatar-candidates" / "outfits"
# wardrobe name -> VRoid Hub download (all: alterations allowed)
OUTFITS = {
    "snow_hoodie": "1002966322078758837",
    "grey_dress": "1487707217172837975",
    "mint_blouse": "2952184614904072712",
    "red_dress": "3303170397502850759",
    "biker_jacket": "3555707717016745752",
    "cream_cargo": "4062857678773817288",
    "black_dress": "4113751028795724452",
    "denim_tie": "4543392870840671797",
    "blouse_navy": "4831363895569171716",
    "autumn_trench": "5415753460978123222",
    "white_dress": "6420222909404783170",
    "hoodie_skirt": "8028327870121147647",
    "knit_shorts": "8095158355822189808",
    # the Ao series by siroihakumai (VRoid Hub: alterations, redistribution and commercial use allowed, no credit needed)
    "vampire": "1204999165323567084",
    "witch_dress": "2677677015271245663",
    "space_suit": "61121190575213457",
    "fantasy_coat": "7931905149146643613",
    "rose_dress": "8755100585825430042",
    "tactical": "3568652502349812865",
}
# outfits whose sheer legwear is painted on the skin: the skin recolour caught the tights (pale grey legs);
# the donor's skin is close to hers anyway, so its texture is kept as it is
KEEP_SKIN = {"witch_dress"}
EXTRAS = {"catears": ("4543392870840671797", ("Accessory_CatEar",)),
          "wolf": ("1204999165323567084", ("Accessory_CatEar", "Accessory_FoxTail"))}     # grey ears + tail
# hairstyles from the Ao models (recoloured to her hair): wardrobe name -> donor
HAIRS = {"side_swept": "7931905149146643613", "side_ponytail": "61121190575213457", "bob": "8755100585825430042"}
# hats from donors' hair meshes (kept in their own colours): wardrobe extra -> (donor, material marker)
HATS = {"witch_hat": ("2677677015271245663", "HAIR_12")}
SKIP = ("Accessory_",)            # donors' accessories stay out of the outfits (extras are taken on their own)
GAP = 0.004                       # clothes stay this far outside her skin (m)
TEX = 1024                        # outfit textures at most this size (13 outfits at 2048 px filled ~100 MB)


def world_matrices(g: dict) -> list[np.ndarray]:
    from scipy.spatial.transform import Rotation
    n = len(g["nodes"])
    local = []
    for nd in g["nodes"]:
        m = np.eye(4)
        if "matrix" in nd:
            m = np.array(nd["matrix"]).reshape(4, 4).T
        else:
            s = np.diag(list(nd.get("scale", [1, 1, 1])) + [1])
            r = np.eye(4)
            r[:3, :3] = Rotation.from_quat(nd.get("rotation", [0, 0, 0, 1])).as_matrix()
            t = np.eye(4)
            t[:3, 3] = nd.get("translation", [0, 0, 0])
            m = t @ r @ s
        local.append(m)
    parent = {c: i for i, nd in enumerate(g["nodes"]) for c in nd.get("children", [])}
    out: list[np.ndarray | None] = [None] * n

    def w(i):
        if out[i] is None:
            out[i] = (w(parent[i]) if i in parent else np.eye(4)) @ local[i]
        return out[i]
    return [w(i) for i in range(n)]


class Model:
    def __init__(self, path: Path):
        self.g, blob = read_glb(path.read_bytes())
        g = self.g
        self.views = [blob[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]] for v in g["bufferViews"]]
        self.arr, _, self.add_acc = buffers(g, self.views)
        self.vrm1 = "VRMC_vrm" in g.get("extensions", {})
        self.flip = np.array([1.0, 1, 1]) if self.vrm1 else np.array([-1.0, 1, -1])    # VRM 0.x faces -Z
        mi = next(i for i, m in enumerate(g["meshes"]) if m["name"].startswith("Body"))
        self.body_mesh = mi
        self.body_node = next(n for n in g["nodes"] if n.get("mesh") == mi)
        prims = g["meshes"][mi]["primitives"]
        a = prims[0]["attributes"]
        assert all(p["attributes"]["POSITION"] == a["POSITION"] for p in prims)
        self.P = self.arr(a["POSITION"]).astype(float) * self.flip
        self.N = self.arr(a["NORMAL"]).astype(float) * self.flip
        self.UV = self.arr(a["TEXCOORD_0"]).astype(float)
        self.J = self.arr(a["JOINTS_0"]).astype(int)
        self.W = self.arr(a["WEIGHTS_0"]).astype(float)
        self.W /= np.maximum(self.W.sum(1, keepdims=True), 1e-9)
        skin = g["skins"][self.body_node["skin"]]
        self.joint_nodes = skin["joints"]
        self.joints = [g["nodes"][k]["name"] for k in skin["joints"]]
        wm = world_matrices(g)
        F = np.diag(list(self.flip) + [1])
        self.bone = {g["nodes"][k]["name"]: F @ wm[k] @ F for k in range(len(g["nodes"]))}
        self.parent = {g["nodes"][c]["name"]: nd["name"] for nd in g["nodes"] for c in nd.get("children", [])}
        self.prims = [(self.mat_name(p), self.arr(p["indices"]).reshape(-1).astype(int), p) for p in prims]

    def mat_name(self, p) -> str:
        return self.g["materials"][p["material"]]["name"].replace(" (Instance)", "")

    def skin_tris(self) -> np.ndarray:
        return np.concatenate([t for n, t, _ in self.prims if "SKIN" in n]).reshape(-1, 3)

    def image(self, tex: int) -> Image.Image:
        src = self.g["images"][self.g["textures"][tex]["source"]]
        return Image.open(io.BytesIO(self.views[src["bufferView"]])).convert("RGBA")


def skin_tone(img: Image.Image, uv: np.ndarray) -> np.ndarray:
    a = np.asarray(img).astype(float)
    h, w = a.shape[:2]
    px = a[np.clip((uv[:, 1] % 1) * h, 0, h - 1).astype(int), np.clip((uv[:, 0] % 1) * w, 0, w - 1).astype(int)]
    px = px[px[:, 3] > 200][:, :3]
    return np.median(px, 0)


def recolour_skin(img: Image.Image, have: np.ndarray, want: np.ndarray) -> Image.Image:
    """Pixels near the donor's skin tone take hers; everything else (tights, socks, underwear) stays."""
    a = np.asarray(img).astype(float)
    rgb = a[..., :3]
    # compare chroma and brightness loosely: shaded skin is darker but the same hue
    lum = rgb.mean(-1, keepdims=True) + 1e-3
    chroma = rgb / lum
    hc = have / have.mean()
    d = np.linalg.norm(chroma - hc, axis=-1)
    bright = (lum[..., 0] / have.mean())
    mask = np.clip(1 - (d - 0.08) / 0.12, 0, 1) * np.clip((bright - 0.45) / 0.15, 0, 1)
    out = rgb * (want / have)
    a[..., :3] = np.clip(rgb * (1 - mask[..., None]) + out * mask[..., None], 0, 255)
    return Image.fromarray(a.astype(np.uint8), "RGBA")


def carry(points: np.ndarray, J: np.ndarray, W: np.ndarray, donor: Model, her: Model) -> np.ndarray:
    """Linear blend skinning from the donor's rest bones onto hers (same bone names)."""
    out = np.zeros_like(points)
    for slot in np.unique(J):
        name = donor.joints[slot]
        nm = name
        while nm not in her.bone and nm in donor.parent:
            nm = donor.parent[nm]
        if nm in her.bone and nm in donor.bone:
            M = her.bone[nm] @ np.linalg.inv(donor.bone[nm])
            if nm != name:          # a bone she lacks: ride its nearest ancestor she has
                pass
        else:
            M = np.eye(4)
        w = (W * (J == slot)).sum(1)
        sel = w > 0
        if sel.any():
            ph = np.c_[points[sel], np.ones(sel.sum())]
            out[sel] += w[sel, None] * (ph @ M.T)[:, :3]
    return out


def joint_map(donor: Model, her: Model) -> np.ndarray:
    def to_her(name: str) -> int:
        while name not in her.joints:
            name = donor.parent[name]
        return her.joints.index(name)
    return np.array([to_her(n) for n in donor.joints], np.uint16)


SKIRT_BONES = ("Skirt",)          # donors' skirt / coat-tail spring bones (she has none to carry them)
LEG_BONES = ("Hips", "UpperLeg", "LowerLeg", "Foot", "Spine")


def drape_weights(pos: np.ndarray, tris: np.ndarray, J: np.ndarray, W: np.ndarray, donor: Model, her: Model,
                  jm: np.ndarray, skin_v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Skirts and coat tails ride the donor's own spring bones, which she doesn't have: mapped to her hips
    they stayed rigid, so when she sat down her thighs came up through the cloth and the hem hung to the
    floor. Instead such cloth takes the weights of her skin nearest to it (hips, thighs, knees), smoothed
    over the cloth, so a skirt lies over her lap when she sits and over her knees when she lies down."""
    nj = len(her.joints)
    skirt = np.array([any(s in n for s in SKIRT_BONES) for n in donor.joints])
    frac = (W * skirt[J]).sum(1)
    hit = np.where(frac > 0)[0]
    Jh = jm[J]
    if not len(hit):
        return Jh, W
    # her skin around the hips and legs, with its weights
    legs = np.array([any(s in n for s in LEG_BONES) for n in her.joints])
    hv = skin_v[legs[her.J[skin_v, np.argmax(her.W[skin_v], 1)]]]
    # nearest by height first: a flared hem at knee height belongs to her knees, not the thigh it's
    # closest to in a straight line (so sitting, the hem falls over her knees instead of fanning out)
    sy = np.array([1.0, 3.0, 1.0])
    tree = cKDTree(her.P[hv] * sy)
    d, k = tree.query(pos[hit] * sy, 12)
    g = np.exp(-((d - d[:, :1]) / 0.03) ** 2)
    g /= g.sum(1, keepdims=True)
    dense = np.zeros((len(hit), nj))
    for c in range(12):
        src = hv[k[:, c]]
        for s in range(4):
            np.add.at(dense, (np.arange(len(hit)), her.J[src, s]), g[:, c] * her.W[src, s])
    # smooth over the cloth so neighbouring vertices don't split between left and right thigh
    row = {v: i for i, v in enumerate(hit)}
    nb: list[set[int]] = [set() for _ in hit]
    for a, b, c in tris.reshape(-1, 3):
        for x, y in ((a, b), (b, c), (c, a)):
            if x in row and y in row:
                nb[row[x]].add(row[y]); nb[row[y]].add(row[x])
    for _ in range(6):
        nxt = dense.copy()
        for i, ns in enumerate(nb):
            if ns:
                nxt[i] = 0.5 * dense[i] + 0.5 * dense[list(ns)].mean(0)
        dense = nxt
    # keep the vertex's own non-skirt weights (a waistband on her spine), the skirt share goes to her skin's
    own = np.zeros((len(hit), nj))
    for s in range(4):
        keep = ~skirt[J[hit, s]]
        np.add.at(own, (np.arange(len(hit)), Jh[hit, s]), W[hit, s] * keep)
    dense = own + dense * frac[hit, None]
    top = np.argsort(-dense, 1)[:, :4]
    tw = np.take_along_axis(dense, top, 1)
    tw /= np.maximum(tw.sum(1, keepdims=True), 1e-9)
    J2, W2 = Jh.copy(), W.copy()
    J2[hit], W2[hit] = top, tw
    return J2.astype(np.uint16), W2


def push_out(P: np.ndarray, skinP: np.ndarray, skinN: np.ndarray, gap: float = GAP) -> np.ndarray:
    """Clothing vertices inside her skin (or nearer than gap) move out along the skin's normal."""
    tree = cKDTree(skinP)
    d, k = tree.query(P, 6)
    w = 1 / np.maximum(d, 1e-4) ** 2
    w /= w.sum(1, keepdims=True)
    at = (skinP[k] * w[..., None]).sum(1)
    n = (skinN[k] * w[..., None]).sum(1)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-6)
    out = ((P - at) * n).sum(1)
    near = d[:, 0] < 0.08                       # only where skin is right under the cloth
    move = np.where(near & (out < gap), gap - out, 0)
    return P + n * move[:, None]


class Builder:
    def __init__(self):
        self.her = Model(BASE)
        g = self.her.g
        self.skin_mat = next(i for i, m in enumerate(g["materials"]) if "Body_00_SKIN" in m["name"])
        self.cloth_mat = next(i for i, m in enumerate(g["materials"]) if "Tops" in m["name"] and "CLOTH" in m["name"])
        her_skin_tex = g["materials"][self.skin_mat]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
        sv = np.unique(self.her.skin_tris())
        self.her_tone = skin_tone(self.her.image(her_skin_tex), self.her.UV[sv])
        self.her_skin_v = sv

    # ---- material helpers (VRM 1.0 MToon like hers, donor textures) ----
    def add_image(self, img_bytes: bytes, name: str) -> int:
        g = self.her.g
        self.her.views.append(img_bytes)
        g["bufferViews"].append({"buffer": 0, "byteOffset": 0, "byteLength": len(img_bytes)})
        g["images"].append({"name": name, "mimeType": "image/png", "bufferView": len(g["bufferViews"]) - 1})
        sampler = g["textures"][0].get("sampler", 0)
        g["textures"].append({"sampler": sampler, "source": len(g["images"]) - 1})
        return len(g["textures"]) - 1

    def material(self, template: int, name: str, tex: int, normal: int | None, donor_mat: dict) -> int:
        g = self.her.g
        m = json.loads(json.dumps(g["materials"][template]))
        m["name"] = name
        m["pbrMetallicRoughness"]["baseColorTexture"]["index"] = tex
        m["pbrMetallicRoughness"]["baseColorFactor"] = [1, 1, 1, 1]
        mt = m["extensions"]["VRMC_materials_mtoon"]
        mt["shadeMultiplyTexture"]["index"] = tex
        mt["shadeColorFactor"] = [0.86, 0.84, 0.86]
        mt.pop("matcapTexture", None)
        mt["matcapFactor"] = [0, 0, 0]
        m.pop("emissiveTexture", None)
        m["emissiveFactor"] = [0, 0, 0]
        if normal is not None:
            m["normalTexture"] = {"index": normal, "scale": 1}
        else:
            m.pop("normalTexture", None)
        m["alphaMode"] = donor_mat.get("alphaMode", "OPAQUE")
        if m["alphaMode"] == "MASK":
            m["alphaCutoff"] = donor_mat.get("alphaCutoff", 0.5)
        else:
            m.pop("alphaCutoff", None)
        m["doubleSided"] = donor_mat.get("doubleSided", False)
        g["materials"].append(m)
        return len(g["materials"]) - 1

    def donor_texture(self, donor: Model, tex: int, name: str, recolour=None) -> int:
        img = donor.image(tex)
        if recolour is not None:
            img = recolour(img)
        if max(img.size) > TEX:
            img = img.resize((min(TEX, img.width), min(TEX, img.height)), Image.LANCZOS)
        return self.add_image(png(img), name)

    # ---- one outfit ----
    def outfit(self, name: str, file: str, only: tuple[str, ...] | None = None, prefix: str = "Outfit_"):
        her, g = self.her, self.her.g
        donor = Model(DONORS / f"{file}.vrm")
        jm = joint_map(donor, her)
        pos = carry(donor.P, donor.J, donor.W, donor, her)
        # where her skin really is: donor skin vertices that match hers by UV
        dsv = np.unique(donor.skin_tris())
        tree = cKDTree(her.UV[self.her_skin_v])
        d, k = tree.query(donor.UV[dsv])
        hit = d < 1e-4
        src, dst = dsv[hit], self.her_skin_v[k[hit]]
        # drop pairs that are far apart after carrying (seam duplicates matched across the body)
        ok = np.linalg.norm(pos[src] - her.P[dst], axis=1) < 0.05
        src, dst = src[ok], dst[ok]
        fix = her.P[dst] - pos[src]
        same_layout = len(src) > 0.6 * len(dsv)          # older VRoid bodies (F00) share only some of the UV layout
        if same_layout:
            ft = cKDTree(donor.P[src])
            dd, kk = ft.query(donor.P, 8)
            w = 1 / np.maximum(dd, 2e-3) ** 2
            w /= w.sum(1, keepdims=True)
            fade = np.clip(1 - (dd[:, 0] - 0.04) / 0.08, 0, 1)    # far from any matched skin: bones only
            pos = pos + (fix[kk] * w[..., None]).sum(1) * fade[:, None]
            pos[src] = her.P[dst]
        normals = donor.N            # rest normals barely turn with these small bone moves

        prims = []
        parts = [(n, t, p) for n, t, p in donor.prims]
        if only:
            parts = [x for x in parts if any(o in x[0] for o in only)]
        else:
            parts = [x for x in parts if not any(s in x[0] for s in SKIP) and not any(s in x[0] for s in ("FACE", "EYE", "HAIR"))]
        skin_idx = np.unique(np.concatenate([t for n, t, _ in parts if "SKIN" in n])) if any("SKIN" in n for n, _, _ in parts) else np.array([], int)
        skinP, skinN = (pos[skin_idx], normals[skin_idx]) if len(skin_idx) else (her.P[self.her_skin_v], her.N[self.her_skin_v])
        cloth_v = np.unique(np.concatenate([t for n, t, _ in parts if "SKIN" not in n])) if any("SKIN" not in n for n, _, _ in parts) else np.array([], int)
        final = pos.copy()
        if len(cloth_v):
            final[cloth_v] = push_out(pos[cloth_v], skinP, skinN)
        all_tris = np.concatenate([t for _, t, _ in parts]) if parts else np.array([], int)
        J4, W4 = drape_weights(final, all_tris, donor.J, donor.W, donor, her, jm, self.her_skin_v)
        tone = None
        for mname, tris, p in parts:
            used, local = np.unique(tris, return_inverse=True)
            dm = donor.g["materials"][p["material"]]
            pbr = dm.get("pbrMetallicRoughness", {})
            tex = pbr.get("baseColorTexture", {}).get("index")
            if tex is None:
                continue
            short = mname.split("_")[-2] if "CLOTH" in mname else "Skin"
            if "SKIN" in mname:
                if tone is None:
                    tone = skin_tone(donor.image(tex), donor.UV[used])
                recolour = None if name in KEEP_SKIN else (lambda im: recolour_skin(im, tone, self.her_tone))
                new_tex = self.donor_texture(donor, tex, f"{prefix}{name}_skin", recolour)
                mat = self.material(self.skin_mat, f"{prefix}{name}_Body_SKIN", new_tex, None, dm)
            else:
                new_tex = self.donor_texture(donor, tex, f"{prefix}{name}_{short}")
                ntex = dm.get("normalTexture", {}).get("index")
                normal = self.donor_texture(donor, ntex, f"{prefix}{name}_{short}_normal") if ntex is not None else None
                mat = self.material(self.cloth_mat, f"Wear_{name}_{short}_{len(prims)}", new_tex, normal, dm)
            Pn = final[used].astype(np.float32)
            Pn_file = Pn * her.flip.astype(np.float32)
            prim = {"attributes": {
                "POSITION": her.add_acc(Pn_file, "VEC3", 5126),
                "NORMAL": her.add_acc((normals[used] * her.flip).astype(np.float32), "VEC3", 5126),
                "TEXCOORD_0": her.add_acc(donor.UV[used].astype(np.float32), "VEC2", 5126),
                "JOINTS_0": her.add_acc(J4[used].astype(np.uint16), "VEC4", 5123),
                "WEIGHTS_0": her.add_acc(W4[used].astype(np.float32), "VEC4", 5126)},
                "indices": her.add_acc(local.astype(np.uint32), "SCALAR", 5125), "material": mat, "mode": 4}
            acc = g["accessors"][prim["attributes"]["POSITION"]]
            acc["min"], acc["max"] = Pn_file.min(0).tolist(), Pn_file.max(0).tolist()
            prims.append(prim)
        g["meshes"].append({"name": f"Wear_{name}", "primitives": prims})
        g["nodes"].append({"name": f"{prefix}{name}", "mesh": len(g["meshes"]) - 1, "skin": her.body_node["skin"]})
        g["scenes"][g.get("scene", 0)]["nodes"].append(len(g["nodes"]) - 1)
        print(f"{prefix}{name}: {len(prims)} parts, matched skin {len(src)}")

    # ---- one hairstyle (or a hat) from a donor's Hair mesh, with its hair bones and their springs ----
    def face_size(self, m: Model) -> float:
        """Width of the face skin (m): how big the head is, to fit a donor's hair to hers."""
        g = m.g
        fn = next(n for n in g["nodes"] if n.get("name") == "Face" and "mesh" in n)
        prims = g["meshes"][fn["mesh"]]["primitives"]
        P = m.arr(prims[0]["attributes"]["POSITION"]).astype(float)
        skin = np.unique(np.concatenate([m.arr(p["indices"]).reshape(-1) for p in prims
                                         if "SKIN" in g["materials"][p["material"]]["name"]]))
        return float(np.ptp(P[skin, 0]))

    def hairstyle(self, name: str, file: str, keep=None, prefix: str = "Hairstyle_", recolour: bool = True):
        """`keep(material name, vertices) -> bool` picks the donor's hair pieces (e.g. only the hat)."""
        her, g = self.her, self.her.g
        donor = Model(DONORS / f"{file}.vrm")
        dg = donor.g
        hn = next(n for n in dg["nodes"] if n.get("name") == "Hair" and "mesh" in n)
        prims = dg["meshes"][hn["mesh"]]["primitives"]
        a = prims[0]["attributes"]
        P = donor.arr(a["POSITION"]).astype(float) * donor.flip
        N = donor.arr(a["NORMAL"]).astype(float) * donor.flip
        UV = donor.arr(a["TEXCOORD_0"]).astype(float)
        J = donor.arr(a["JOINTS_0"]).astype(int)
        W = donor.arr(a["WEIGHTS_0"]).astype(float)
        W /= np.maximum(W.sum(1, keepdims=True), 1e-9)
        skin_nodes = dg["skins"][hn["skin"]]["joints"]
        jnames = [dg["nodes"][k]["name"] for k in skin_nodes]
        # her head and the donor's: move onto her head, scaled by face width
        s = self.face_size(her) / self.face_size(donor)
        hd, hh = donor.bone["J_Bip_C_Head"][:3, 3], her.bone["J_Bip_C_Head"][:3, 3]
        fit = lambda p: (p - hd) * s + hh
        parts = [(dg["materials"][p["material"]], donor.arr(p["indices"]).reshape(-1).astype(int)) for p in prims]
        if keep is not None:
            parts = [(m, t) for m, t in parts if keep(m["name"], P[np.unique(t)])]
        used_j = np.unique(J[np.unique(np.concatenate([t for _, t in parts]))][W[np.unique(np.concatenate([t for _, t in parts]))] > 0])
        # bones: her own where she has the name (head, neck...), new nodes for the donor's hair chains
        dname_to_node = {dg["nodes"][k]["name"]: k for k in range(len(dg["nodes"]))}
        her_idx = {n["name"]: i for i, n in enumerate(g["nodes"])}
        made: dict[str, int] = {}
        world: dict[int, np.ndarray] = {}
        wm = world_matrices(g)

        def node_for(dn: str) -> int:
            if dn in made:
                return made[dn]
            if not dn.startswith("J_Sec_") and dn in her_idx:
                return her_idx[dn]
            parent = donor.parent.get(dn, "J_Bip_C_Head")
            pi = node_for(parent)
            pw = world[pi] if pi in world else wm[pi]
            pos = fit(donor.bone[dn][:3, 3])
            local = np.linalg.inv(pw) @ np.r_[pos, 1]
            g["nodes"].append({"name": f"Bone_{name}_{dn}", "translation": local[:3].tolist()})   # not "<prefix>...": the wardrobe lists those
            ni = len(g["nodes"]) - 1
            g["nodes"][pi].setdefault("children", []).append(ni)
            w = np.eye(4)
            w[:3, 3] = pos
            world[ni] = w
            made[dn] = ni
            return ni

        # whole chains (down to the tips), so the springs have their end joints
        def chain_down(dn: str):
            node_for(dn)
            for c in dg["nodes"][dname_to_node[dn]].get("children", []):
                cn = dg["nodes"][c]["name"]
                if cn.startswith("J_Sec_"):
                    chain_down(cn)
        for j in used_j:
            if jnames[j].startswith("J_Sec_"):
                chain_down(jnames[j])
        joints = []
        for jn in jnames:
            if jn.startswith("J_Sec_") or jn in her_idx:
                joints.append(node_for(jn))
            else:
                joints.append(her_idx["J_Bip_C_Head"])     # anything else: rides her head
        ibm = np.stack([np.linalg.inv(world[k] if k in world else wm[k]).T for k in joints]).astype(np.float32)
        g["skins"].append({"joints": joints, "inverseBindMatrices": her.add_acc(ibm.reshape(-1, 16), "MAT4", 5126)})
        skin_i = len(g["skins"]) - 1
        # springs: the donor's hair bone groups, as VRM 1.0 chains (her own colliders)
        sb = g["extensions"]["VRMC_springBone"]
        sa = dg["extensions"].get("VRM", {}).get("secondaryAnimation", {})
        her_cg = sb["springs"][next(i for i, sp in enumerate(sb["springs"]) if sp.get("name") == "Hair")].get("colliderGroups", [])
        for grp in sa.get("boneGroups", []):
            for root in grp["bones"]:
                rn = dg["nodes"][root]["name"]
                if rn not in made:
                    continue
                chain, k = [], root
                while True:
                    chain.append(made[dg["nodes"][k]["name"]])
                    kids = [c for c in dg["nodes"][k].get("children", []) if dg["nodes"][c]["name"] in made]
                    if not kids:
                        break
                    k = kids[0]
                gd = grp.get("gravityDir", {"x": 0, "y": -1, "z": 0})
                js = [{"node": n, "hitRadius": grp.get("hitRadius", 0.02) * s, "stiffness": grp.get("stiffiness", 1.0),
                       "gravityPower": grp.get("gravityPower", 0), "gravityDir": [gd["x"], gd["y"], gd["z"]],
                       "dragForce": grp.get("dragForce", 0.4)} for n in chain[:-1]] + [{"node": chain[-1]}]
                sb["springs"].append({"name": f"{prefix}{name}", "joints": js, "colliderGroups": her_cg, "center": 0})
        # her hair colour: the donor's hair shading kept, her tone
        her_hair = next(i for i, m in enumerate(g["materials"]) if "_HAIR" in m["name"] and "HairBack" not in m["name"])
        tone = None
        if recolour:
            ht = g["materials"][her_hair]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
            hi = np.asarray(self.her.image(ht)).astype(float)
            tone = np.median(hi[hi[..., 3] > 200][:, :3], 0)
        # pieces: (material, triangles, positions, normals, uvs, joints, weights); a whole hairstyle also takes the
        # donor's scalp hair (HairBack, part of its body mesh), since outfits hide her body mesh and its scalp
        pieces = [(m, t, fit(P), N, UV, J, W) for m, t in parts]
        if keep is None:
            head_slot = jnames.index("J_Bip_C_Head")
            to_hair = np.array([jnames.index(n) if n in jnames else head_slot for n in donor.joints])
            for mname, t, pr in donor.prims:
                if "HairBack" in mname:
                    pieces.append((dg["materials"][pr["material"]], t, fit(donor.P), donor.N, donor.UV, to_hair[donor.J], donor.W))
        out = []
        for m, tris, Pf, N, UV, J, W in pieces:
            used, local = np.unique(tris, return_inverse=True)
            tex = m.get("pbrMetallicRoughness", {}).get("baseColorTexture", {}).get("index")
            if tex is None:
                continue
            def dark(im, tone=tone):
                arr = np.asarray(im).astype(float)
                lum = arr[..., :3].mean(-1)
                ok = arr[..., 3] > 30
                mean = lum[ok].mean() if ok.any() else 128
                k = np.clip(lum / mean, 0, 3) ** 0.85
                arr[..., :3] = np.clip(tone * k[..., None], 0, 255)
                return Image.fromarray(arr.astype(np.uint8), "RGBA")
            new_tex = self.donor_texture(donor, tex, f"{prefix}{name}_{len(out)}", dark if tone is not None else None)
            mat = self.material(her_hair, f"{prefix}{name}_{len(out)}", new_tex, None, m)
            Pn = Pf[used].astype(np.float32)
            prim = {"attributes": {
                "POSITION": her.add_acc(Pn, "VEC3", 5126),
                "NORMAL": her.add_acc(N[used].astype(np.float32), "VEC3", 5126),
                "TEXCOORD_0": her.add_acc(UV[used].astype(np.float32), "VEC2", 5126),
                "JOINTS_0": her.add_acc(J[used].astype(np.uint16), "VEC4", 5123),
                "WEIGHTS_0": her.add_acc(W[used].astype(np.float32), "VEC4", 5126)},
                "indices": her.add_acc(local.astype(np.uint32), "SCALAR", 5125), "material": mat, "mode": 4}
            acc = g["accessors"][prim["attributes"]["POSITION"]]
            acc["min"], acc["max"] = Pn.min(0).tolist(), Pn.max(0).tolist()
            out.append(prim)
        # (the mesh's own name must not start with the prefix: three names a mesh's parts after it, and the
        # wardrobe would list and hide each part as a style of its own)
        g["meshes"].append({"name": f"Mesh_{name}", "primitives": out})
        g["nodes"].append({"name": f"{prefix}{name}", "mesh": len(g["meshes"]) - 1, "skin": skin_i})
        g["scenes"][g.get("scene", 0)]["nodes"].append(len(g["nodes"]) - 1)
        print(f"{prefix}{name}: {len(out)} parts, {len(made)} hair bones, head x{s:.3f}")

    def save(self):
        OUT.write_bytes(write_glb(self.her.g, self.her.views))


def main():
    names = sys.argv[1:] or list(OUTFITS)
    b = Builder()
    for n in names:
        if n in OUTFITS:
            b.outfit(n, OUTFITS[n])
    for n, (file, parts) in EXTRAS.items():
        b.outfit(n, file, only=parts, prefix="Extra_")
    for n, file in HAIRS.items():
        b.hairstyle(n, file)
    for n, (file, marker) in HATS.items():
        b.hairstyle(n, file, keep=lambda mat, _p, marker=marker: marker in mat, prefix="Extra_", recolour=False)
    b.save()
    print("wrote", OUT, round(OUT.stat().st_size / 1e6, 1), "MB")


if __name__ == "__main__":
    main()
