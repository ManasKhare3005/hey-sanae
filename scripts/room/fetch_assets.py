"""Download the CC0 (Poly Haven) furniture and textures for her room into models/room/.

    .venv\\Scripts\\python scripts\\room\\fetch_assets.py
Files already there are kept (md5-checked by size). All assets are CC0: https://polyhaven.com/license
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "models" / "room"
UA = {"User-Agent": "sanae-room-builder"}
MODELS = ["Sofa_01", "throw_pillows_01", "potted_plant_04", "potted_plant_02", "Shelf_01", "decorative_book_set_01",
          "ceramic_vase_03", "side_table_01", "hanging_picture_frame_02", "book_encyclopedia_set_01"]
TEXTURES = ["painted_plaster_wall", "wood_floor", "rough_linen"]
RES = "2k"


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return r.read()


def fetch(url: str, size: int, dest: Path):
    if dest.exists() and dest.stat().st_size == size:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(get(url))


def main():
    for name in MODELS:
        files = json.loads(get(f"https://api.polyhaven.com/files/{name}"))
        if "gltf" not in files:
            print("skipped (no glTF):", name, flush=True)
            continue
        gl = files["gltf"].get(RES) or files["gltf"]["1k"]
        main_file = gl["gltf"]
        folder = OUT / "models" / name
        fetch(main_file["url"], main_file["size"], folder / f"{name}.gltf")
        for rel, info in main_file.get("include", {}).items():
            fetch(info["url"], info["size"], folder / rel)
        print("model", name, flush=True)
    for name in TEXTURES:
        files = json.loads(get(f"https://api.polyhaven.com/files/{name}"))
        for kind, key in (("diff", "Diffuse"), ("nor", "nor_gl"), ("rough", "Rough"), ("ao", "AO")):
            if key not in files:
                continue
            res = files[key].get(RES) or files[key]["1k"]
            info = res.get("jpg") or res.get("png")
            fetch(info["url"], info["size"], OUT / "textures" / name / f"{kind}.{info['url'].rsplit('.', 1)[1]}")
        print("texture", name, flush=True)
    print("assets in", OUT)


if __name__ == "__main__":
    sys.exit(main())
