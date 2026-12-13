"""Two finishing passes on Sanae's model (run by lookalike.build after the outfit and hair edits):

fuller(): VRoid's base body is very thin (anime proportions: stick legs, narrow hips, thin neck and
arms). Every skinned vertex is pushed away from the bones it follows, by a factor that varies along
each bone (thighs and calves fuller, knees/ankles/wrists less), so body, tights, skirt, jacket and hair
all move together and nothing pokes through. Face and head are untouched (her face stays hers).

hair_chains(): the hair was lengthened in October (lookalike.lengthen_hair) but its spring-bone chains
still ended at the shoulders, so everything below hung off the last joint like a stick. Each chain gets
new joints down to the hair's end (following the locks' path), the lower hair is re-weighted onto them,
and the springs are softened (less stiff, a little gravity) so the hair sways and settles after she moves.
"""
from __future__ import annotations

import numpy as np

# radial factor along each bone (start, middle, end); bones not listed (and their children) stay as they are
PROFILE = {
    "hips": (1.1, 1.1, 1.06),
    "spine": (1.05, 1.04, 1.03),
    "chest": (1.03, 1.02, 1.0),
    "neck": (1.16, 1.13, 1.06),
    "UpperLeg": (1.3, 1.26, 1.12),
    "LowerLeg": (1.12, 1.22, 1.04),
    "Shoulder": (1.06, 1.06, 1.06),
    "UpperArm": (1.16, 1.15, 1.08),
    "LowerArm": (1.1, 1.1, 1.02),
}
TAIL = {"hips": "spine", "spine": "chest", "chest": "upperChest", "upperChest": "neck", "neck": "head",
        "UpperLeg": "LowerLeg", "LowerLeg": "Foot", "Shoulder": "UpperArm", "UpperArm": "LowerArm", "LowerArm": "Hand"}
# colliders the hair rests on grow with the body (+ room for the jacket on the chest)
COLLIDER_GROW = {"J_Bip_C_Spine": (1.03, 0.01), "J_Bip_C_UpperChest": (1.0, 0.012), "J_Bip_C_Neck": (1.1, 0.0),
                 "UpperArm": (1.1, 0.008), "LowerArm": (1.06, 0.0)}

HAIR_JOINTS = 3            # new joints per chain, down to the hair's end
SPRING = {"stiffiness": 0.42, "gravityPower": 0.12, "gravityDir": {"x": 0, "y": -1, "z": 0}, "dragForce": 0.32,
          "hitRadius": 0.018}


def _world(nodes: list[dict]) -> tuple[np.ndarray, dict[int, int]]:
    parent = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}
    pos = np.zeros((len(nodes), 3))
    for i in range(len(nodes)):
        j = i
        while j is not None:
            assert nodes[j].get("rotation", [0, 0, 0, 1]) == [0, 0, 0, 1] and "matrix" not in nodes[j]
            pos[i] += nodes[j].get("translation", [0, 0, 0])
            j = parent.get(j)
    return pos, parent


def _key(bone: str) -> str:
    """'leftUpperLeg' -> 'UpperLeg'; 'hips' -> 'hips'."""
    for side in ("left", "right"):
        if bone.startswith(side):
            return bone[len(side):]
    return bone


def _bone_rules(gltf: dict):
    """node index -> (head, tail, profile) for the bone whose shape a node's vertices follow (its nearest
    humanoid ancestor; the head and anything under it get None)."""
    nodes = gltf["nodes"]
    pos, parent = _world(nodes)
    human = {h["node"]: h["bone"] for h in gltf["extensions"]["VRM"]["humanoid"]["humanBones"]}
    by_bone = {b: n for n, b in human.items()}
    rules = {}
    for i in range(len(nodes)):
        j = i
        while j is not None and j not in human:
            j = parent.get(j)
        if j is None:
            rules[i] = None
            continue
        bone = human[j]
        key = _key(bone)
        if key not in PROFILE:
            rules[i] = None
            continue
        side = bone[: len(bone) - len(key)]
        tail = TAIL[key]
        tail_bone = side + tail if side and tail[0].isupper() else tail
        if tail_bone not in by_bone:                 # e.g. no upperChest: fall back to the neck
            tail_bone = "neck"
        rules[i] = (pos[j], pos[by_bone[tail_bone]], PROFILE[key])
    return rules


def _push(v: np.ndarray, head: np.ndarray, tail: np.ndarray, prof) -> np.ndarray:
    axis = tail - head
    length = np.linalg.norm(axis)
    d = axis / length
    s = (v - head) @ d
    t = np.clip(s / length, 0, 1)
    radial = (v - head) - np.outer(s, d)              # away from the bone's line
    f = np.where(t < 0.5, prof[0] + (prof[1] - prof[0]) * t * 2, prof[1] + (prof[2] - prof[1]) * (t - 0.5) * 2)
    return radial * (f - 1)[:, None]


def fuller(gltf: dict, views: list[bytes], arr, put) -> int:
    """arr(acc) -> np array, put(acc, array) writes it back. Returns how many vertices moved."""
    rules = _bone_rules(gltf)
    done, moved = set(), 0
    for ni, node in enumerate(gltf["nodes"]):
        if "mesh" not in node or "skin" not in node:
            continue
        joints = gltf["skins"][node["skin"]]["joints"]
        for prim in gltf["meshes"][node["mesh"]]["primitives"]:
            a = prim["attributes"]
            if a["POSITION"] in done:
                continue
            done.add(a["POSITION"])
            v, J, W = arr(a["POSITION"]), arr(a["JOINTS_0"]).astype(int), arr(a["WEIGHTS_0"])
            disp = np.zeros_like(v)
            for k in range(4):
                for slot in np.unique(J[:, k]):
                    rule = rules[joints[slot]]
                    sel = (J[:, k] == slot) & (W[:, k] > 0)
                    if rule is None or not sel.any():
                        continue
                    disp[sel] += W[sel, k:k + 1] * _push(v[sel], *rule)
            moved += int((np.linalg.norm(disp, axis=1) > 1e-5).sum())
            put(a["POSITION"], (v + disp).astype(np.float32))
    sa = gltf["extensions"]["VRM"]["secondaryAnimation"]
    for group in sa["colliderGroups"]:
        name = gltf["nodes"][group["node"]]["name"]
        grow = next((g for k, g in COLLIDER_GROW.items() if k in name), None)
        if grow:
            for c in group["colliders"]:
                c["radius"] = c["radius"] * grow[0] + grow[1]
    return moved


def hair_chains(gltf: dict, views: list[bytes], arr, put, add_acc, hair_bottom: float) -> int:
    """Extend the hair's spring chains down to hair_bottom and re-weight the hair below the old ends.
    add_acc(array, type, componentType) -> new accessor index. Returns the number of joints added."""
    nodes = gltf["nodes"]
    pos, parent = _world(nodes)
    hair_node = next(n for n in nodes if n.get("mesh") is not None and gltf["meshes"][n["mesh"]]["name"] == "Hair001.baked")
    skin = gltf["skins"][hair_node["skin"]]
    joints = skin["joints"]
    attrs = gltf["meshes"][hair_node["mesh"]]["primitives"][0]["attributes"]
    v, J, W = arr(attrs["POSITION"]), arr(attrs["JOINTS_0"]).astype(int), arr(attrs["WEIGHTS_0"])
    ibm = arr(skin["inverseBindMatrices"]).reshape(-1, 4, 4).copy()
    sa = gltf["extensions"]["VRM"]["secondaryAnimation"]
    dominant = np.array(joints)[J[np.arange(len(J)), W.argmax(1)]]
    added = 0
    new_ibm = []
    for group in sa["boneGroups"]:
        if not nodes[group["bones"][0]]["name"].startswith("Hair"):
            continue
        group.update(SPRING)
        for root in group["bones"]:
            chain = [root]
            while nodes[chain[-1]].get("children"):
                chain.append(nodes[chain[-1]]["children"][0])
            end = chain[-1]
            top = pos[end][1]
            mine = np.isin(dominant, chain) & (v[:, 1] < top - 0.02)
            if mine.sum() < 20 or top - hair_bottom < 0.08:
                continue
            # joints at even heights down to the hair's end, each at the centre of the hair around it
            heights = np.linspace(top, hair_bottom + 0.02, HAIR_JOINTS + 1)[1:]
            prev, path = end, [pos[end]]
            for h in heights:
                near = mine & (np.abs(v[:, 1] - h) < 0.04)
                xz = v[near][:, [0, 2]].mean(0) if near.sum() >= 4 else path[-1][[0, 2]]
                p = np.array([xz[0], h, xz[1]])
                nodes.append({"name": f"{nodes[end]['name']}_ext{len(path)}",
                              "translation": (p - pos[prev]).tolist()})
                ni = len(nodes) - 1
                nodes[prev].setdefault("children", []).append(ni)
                pos = np.vstack([pos, p])
                joints.append(ni)
                m = np.eye(4)
                m[:3, 3] = -p
                new_ibm.append(m.T)                          # glTF matrices are column-major
                path.append(p)
                prev = ni
                added += 1
            # weights below the old end: between the two chain joints above and below (by height)
            ids = [joints.index(end)] + list(range(len(joints) - HAIR_JOINTS, len(joints)))
            ys = np.array([q[1] for q in path])
            idx = np.where(mine)[0]
            y = np.clip(v[idx, 1], ys[-1], ys[0])
            k = np.clip(np.searchsorted(-ys, -y, side="right") - 1, 0, len(ys) - 2)
            t = (ys[k] - y) / (ys[k] - ys[k + 1])
            J[idx] = 0
            W[idx] = 0
            J[idx, 0] = np.array(ids)[k]
            J[idx, 1] = np.array(ids)[k + 1]
            W[idx, 0] = 1 - t
            W[idx, 1] = t
    if added:
        put(attrs["JOINTS_0"], J.astype(np.uint16))
        put(attrs["WEIGHTS_0"], W.astype(np.float32))
        all_ibm = np.concatenate([ibm.reshape(-1, 16), np.array(new_ibm).reshape(-1, 16)]).astype(np.float32)
        skin["inverseBindMatrices"] = add_acc(all_ibm.reshape(-1, 16), "MAT4", 5126)
    return added


_DT = {5126: np.float32, 5123: np.uint16, 5121: np.uint8, 5125: np.uint32}
_N = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def buffers(gltf: dict, views: list[bytes]):
    """(arr, put, add_acc) over a glb's accessors; views is edited in place."""
    def arr(i: int) -> np.ndarray:
        a = gltf["accessors"][i]
        assert "byteStride" not in gltf["bufferViews"][a["bufferView"]]
        n = _N[a["type"]]
        return np.frombuffer(views[a["bufferView"]], _DT[a["componentType"]], a["count"] * n,
                             a.get("byteOffset", 0)).reshape(-1, n).copy()

    def put(i: int, data: np.ndarray):
        a = gltf["accessors"][i]
        data = np.ascontiguousarray(data, _DT[a["componentType"]])
        assert data.size == a["count"] * _N[a["type"]]
        view = bytearray(views[a["bufferView"]])
        off = a.get("byteOffset", 0)
        view[off:off + data.nbytes] = data.tobytes()
        views[a["bufferView"]] = bytes(view)
        if "min" in a:
            a["min"], a["max"] = data.min(0).tolist(), data.max(0).tolist()

    def add_acc(data: np.ndarray, kind: str, ctype: int) -> int:
        data = np.ascontiguousarray(data, _DT[ctype])
        views.append(data.tobytes())
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": 0, "byteLength": data.nbytes})
        gltf["accessors"].append({"bufferView": len(gltf["bufferViews"]) - 1, "componentType": ctype,
                                  "count": len(data), "type": kind})
        return len(gltf["accessors"]) - 1

    return arr, put, add_acc


MARK = "sanae_refined"


def refine(gltf: dict, views: list[bytes], hair_bottom: float) -> tuple[int, int]:
    """Both passes, once (a marker in the file's extras keeps them from stacking)."""
    extras = gltf.setdefault("asset", {}).setdefault("extras", {})
    if extras.get(MARK):
        return 0, 0
    arr, put, add_acc = buffers(gltf, views)
    done = fuller(gltf, views, arr, put), hair_chains(gltf, views, arr, put, add_acc, hair_bottom)
    extras[MARK] = 1
    return done


if __name__ == "__main__":
    # refine the built model in place (the old one kept next to it as sanae.before-refine.vrm)
    from .edition import read_glb, write_glb
    from .lookalike import HAIR_BOTTOM, OUT

    data = OUT.read_bytes()
    gltf, blob = read_glb(data)
    views = [blob[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]] for v in gltf["bufferViews"]]
    moved, joints = refine(gltf, views, HAIR_BOTTOM)
    if moved or joints:
        OUT.with_name("sanae.before-refine.vrm").write_bytes(data)
        OUT.write_bytes(write_glb(gltf, views))
    print(f"{moved} vertices fuller, {joints} hair joints added" if moved else "already refined")
