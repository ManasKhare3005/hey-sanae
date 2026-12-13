"""Sanae's hairstyles. Each style is made in Blender (scripts/sanae3d/smooth_hair.py and later style
scripts) and saved as models/hairstyles/<name>.glb: one skinned mesh in her model's coordinates (Blender's
VRM import turns the model round, so x and z come back negated), weighted to her own bones by name.
add_styles() puts every saved style into her VRM as a node "Hairstyle_<name>" with a smooth black hair
material (her hair's MToon, a fine strand texture). Her VRoid hair stays as the style "long".
The page shows one style and hides the others (switching is instant).

    .venv\\Scripts\\python -m sanae.avatar.hairstyles      # add the saved styles to the built model
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from ..config import ROOT
from . import refine
from .edition import read_glb

FOLDER = ROOT / "models" / "hairstyles"
HAIR_BASE = (0.030, 0.026, 0.026)            # black, a touch warm (light still shows the shape)
TEX_SIZE = (256, 512)
MARK = "sanae_hairstyles"


def texture() -> Image.Image:
    """Black hair with fine strands running down it (v = down the hair)."""
    w, h = TEX_SIZE
    rng = np.random.default_rng(3)
    cols = rng.normal(0, 1, w + 8)
    cols = np.convolve(cols, np.ones(5) / 5, "same")[4:-4]
    fine = rng.normal(0, 1, (h, w)) * 0.25
    img = np.ones((h, w)) + 0.12 * cols[None] + 0.04 * fine
    rgb = np.clip(img[..., None] * np.array(HAIR_BASE) * 1000, 0, 255).astype(np.uint8)
    return Image.fromarray(rgb, "RGB").filter(ImageFilter.GaussianBlur((0.3, 1.2))).convert("RGBA")


def _material(gltf: dict, views: list[bytes]) -> int:
    """Her hair's MToon (and glTF) material with the strand texture, opaque, no outline."""
    vrm = gltf["extensions"]["VRM"]
    tmpl_m = next(m for m in gltf["materials"] if m["name"].endswith("HAIR_03"))
    tmpl_p = next(m for m in vrm["materialProperties"] if m["name"].endswith("HAIR_03"))
    buf = io.BytesIO()
    texture().save(buf, "PNG")
    views.append(buf.getvalue())
    gltf["bufferViews"].append({"buffer": 0, "byteOffset": 0, "byteLength": len(views[-1])})
    gltf["images"].append({"name": "Sanae_SmoothHair", "bufferView": len(gltf["bufferViews"]) - 1, "mimeType": "image/png"})
    sampler = gltf["textures"][tmpl_m["pbrMetallicRoughness"]["baseColorTexture"]["index"]].get("sampler", 0)
    gltf["textures"].append({"sampler": sampler, "source": len(gltf["images"]) - 1})
    tex = len(gltf["textures"]) - 1
    mat = json.loads(json.dumps(tmpl_m))
    mat["name"] = "Sanae_SmoothHair_HAIR"
    mat["pbrMetallicRoughness"]["baseColorTexture"] = {"index": tex}
    mat["pbrMetallicRoughness"]["baseColorFactor"] = [1, 1, 1, 1]
    for k in ("normalTexture", "emissiveTexture", "alphaCutoff"):
        mat.pop(k, None)
    mat.update({"alphaMode": "OPAQUE", "doubleSided": False})
    gltf["materials"].append(mat)
    mp = json.loads(json.dumps(tmpl_p))
    mp["name"] = mat["name"]
    mp["renderQueue"] = 2000
    keep = {k: v for k, v in tmpl_p["textureProperties"].items() if k == "_SphereAdd"}
    mp["textureProperties"] = {"_MainTex": tex, "_ShadeTexture": tex, **keep}
    mp["vectorProperties"].update({"_Color": [1, 1, 1, 1], "_ShadeColor": [0.62, 0.56, 0.56, 1],
                                   "_RimColor": [0.35, 0.28, 0.3, 1]})
    mp["floatProperties"].update({"_BlendMode": 0, "_CullMode": 2, "_OutlineWidth": 0.0, "_ZWrite": 1})
    mp["keywordMap"] = {}
    mp["tagMap"] = {"RenderType": "Opaque"}
    vrm["materialProperties"].append(mp)
    return len(gltf["materials"]) - 1


def _load(path: Path):
    """(positions, normals, uv, triangles, joint names per vertex slot, weights) from a style's glb."""
    g, blob = read_glb(path.read_bytes())
    views = [blob[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]] for v in g["bufferViews"]]
    arr, _, _ = refine.buffers(g, views)
    node = next(n for n in g["nodes"] if "mesh" in n and "skin" in n)
    names = [g["nodes"][j]["name"] for j in g["skins"][node["skin"]]["joints"]]
    Ps, Ns, UVs, Ts, Js, Ws, base = [], [], [], [], [], [], 0
    for p in g["meshes"][node["mesh"]]["primitives"]:
        a = p["attributes"]
        P, N = arr(a["POSITION"]), arr(a["NORMAL"])
        P[:, [0, 2]] *= -1                              # Blender's VRM import faced her the other way
        N[:, [0, 2]] *= -1
        Ps.append(P); Ns.append(N); UVs.append(arr(a["TEXCOORD_0"]))
        Js.append(arr(a["JOINTS_0"]).astype(int)); Ws.append(arr(a["WEIGHTS_0"]))
        Ts.append(arr(p["indices"]).reshape(-1, 3) + base)
        base += len(P)
    return (np.concatenate(Ps), np.concatenate(Ns), np.concatenate(UVs), np.concatenate(Ts),
            names, np.concatenate(Js), np.concatenate(Ws))


# where the hair hands over from her head to her neck and chest (bind-pose heights, metres)
HEAD_FROM, CHEST_FROM = 1.40, 1.27


def _body_weights(P: np.ndarray, slot: dict[str, int]):
    """Head -> neck -> upper chest by height. A smooth one-piece style can't hang on dozens of separate
    springy hair bones (they pull it apart); like sculpted hair it moves with her head and rests on her
    shoulders."""
    y = P[:, 1]
    head = np.clip((y - (HEAD_FROM - 0.07)) / 0.07, 0, 1)
    chest = np.clip(((CHEST_FROM + 0.06) - y) / 0.06, 0, 1)
    J = np.zeros((len(P), 4), np.uint16)
    W = np.zeros((len(P), 4), np.float32)
    J[:, 0], J[:, 1], J[:, 2] = slot["J_Bip_C_Head"], slot["J_Bip_C_Neck"], slot["J_Bip_C_UpperChest"]
    W[:, 0], W[:, 2] = head, chest
    W[:, 1] = 1 - head - chest
    return J, W


def saved_styles() -> list[str]:
    return sorted(p.stem for p in FOLDER.glob("*.glb"))


def add_styles(gltf: dict, views: list[bytes], names: list[str] | None = None) -> list[str]:
    """Put the saved styles into her model (once: a marker in the file stops repeats)."""
    extras = gltf.setdefault("asset", {}).setdefault("extras", {})
    if extras.get(MARK):
        return []
    _, _, add_acc = refine.buffers(gltf, views)
    nodes = gltf["nodes"]
    hair_node = next(n for n in nodes if n.get("mesh") is not None and gltf["meshes"][n["mesh"]]["name"] == "Hair001.baked")
    skin_i = hair_node["skin"]
    slot = {nodes[j]["name"]: i for i, j in enumerate(gltf["skins"][skin_i]["joints"])}
    mat = _material(gltf, views)
    added = []
    for name in names or saved_styles():
        P, N, uv, tri, jnames, J, W = _load(FOLDER / f"{name}.glb")
        Jm, W = _body_weights(P, slot)
        prim = {"attributes": {"POSITION": add_acc(P.astype(np.float32), "VEC3", 5126),
                               "NORMAL": add_acc(N.astype(np.float32), "VEC3", 5126),
                               "TEXCOORD_0": add_acc(uv.astype(np.float32), "VEC2", 5126),
                               "JOINTS_0": add_acc(Jm, "VEC4", 5123), "WEIGHTS_0": add_acc(W.astype(np.float32), "VEC4", 5126)},
                "indices": add_acc(tri.astype(np.uint32).reshape(-1), "SCALAR", 5125), "material": mat, "mode": 4}
        acc = gltf["accessors"][prim["attributes"]["POSITION"]]
        acc["min"], acc["max"] = P.min(0).tolist(), P.max(0).tolist()
        gltf["meshes"].append({"name": f"Hairstyle_{name}", "primitives": [prim]})
        nodes.append({"name": f"Hairstyle_{name}", "mesh": len(gltf["meshes"]) - 1, "skin": skin_i})
        gltf["scenes"][gltf.get("scene", 0)]["nodes"].append(len(nodes) - 1)
        added.append(name)
    extras[MARK] = added
    return added


if __name__ == "__main__":
    from .edition import write_glb
    from .lookalike import OUT

    gltf, blob = read_glb(OUT.read_bytes())
    views = [blob[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]] for v in gltf["bufferViews"]]
    added = add_styles(gltf, views)
    if added:
        OUT.write_bytes(write_glb(gltf, views))
    print(f"added {added}" if added else "styles already in the model")
