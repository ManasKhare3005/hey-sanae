"""Lily (sweet.nya's free VRM, VN3 licence: editing allowed, no redistribution) restyled as Sanae.

    python scripts/sanae3d/lily_restyle.py

Reads data/avatar-candidates/lily/lily.vrm (download it yourself from https://booth.pm/en/items/6661966),
writes dashboard/public/avatar/lily-sanae.base.vrm (gitignored, like every model file; lily_wardrobe.py then adds
Sanae's wardrobe and writes lily-sanae.vrm). Sanae's colours are read
from dashboard/public/avatar/sanae-v2.vrm, so the two always match:
  hair   white/lavender -> her dark hair tone, Lily's own shading kept (lum ratio^0.85, as outfits_v2 does)
  eyes   blue-violet irises -> her iris colour, light and dark kept
  MToon  the hair's lavender shade and blue rim -> neutral, so the dark hair doesn't get a purple cast
"""
from __future__ import annotations

import colorsys
import io
import json
import struct
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "data" / "avatar-candidates" / "lily" / "lily.vrm"
HER = ROOT / "dashboard" / "public" / "avatar" / "sanae-v2.vrm"
OUT = ROOT / "dashboard" / "public" / "avatar" / "lily-sanae.base.vrm"   # lily_wardrobe.py adds the wardrobe -> lily-sanae.vrm


class Glb:
    def __init__(self, path: Path):
        b = path.read_bytes()
        n = struct.unpack("<I", b[12:16])[0]
        self.g = json.loads(b[20:20 + n])
        m = struct.unpack("<I", b[20 + n:24 + n])[0]
        self.bin = bytearray(b[28 + n:28 + n + m])

    def image(self, i: int) -> Image.Image:
        bv = self.g["bufferViews"][self.g["images"][i]["bufferView"]]
        o = bv.get("byteOffset", 0)
        return Image.open(io.BytesIO(bytes(self.bin[o:o + bv["byteLength"]]))).convert("RGBA")

    def texture_image(self, material: dict) -> int:
        t = material["pbrMetallicRoughness"]["baseColorTexture"]["index"]
        return self.g["textures"][t]["source"]

    def replace_image(self, i: int, im: Image.Image):
        """New PNG bytes at the end of the buffer (the old ones stay unused: simpler than repacking)."""
        buf = io.BytesIO(); im.save(buf, "PNG", optimize=True)
        while len(self.bin) % 4:
            self.bin.append(0)
        self.g["bufferViews"].append({"buffer": 0, "byteOffset": len(self.bin), "byteLength": len(buf.getvalue())})
        self.bin += buf.getvalue()
        self.g["images"][i]["bufferView"] = len(self.g["bufferViews"]) - 1

    def save(self, path: Path):
        while len(self.bin) % 4:
            self.bin.append(0)
        self.g["buffers"][0]["byteLength"] = len(self.bin)
        js = json.dumps(self.g, ensure_ascii=False, separators=(",", ":")).encode()
        js += b" " * (-len(js) % 4)
        out = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(self.bin))
        out += struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(self.bin), 0x004E4942) + self.bin
        path.write_bytes(out)


def median_colour(im: Image.Image) -> np.ndarray:
    a = np.asarray(im).astype(float)
    return np.median(a[a[..., 3] > 200][:, :3], 0)


def her_colours() -> tuple[np.ndarray, np.ndarray]:
    her = Glb(HER)
    mats = her.g["materials"]
    hair = next(m for m in mats if "_HAIR" in m["name"] and "HairBack" not in m["name"])
    iris = next(m for m in mats if "EyeIris" in m["name"])
    tone = median_colour(her.image(her.texture_image(hair)))
    # the iris: the saturated part of its texture (the rest of the atlas is white/transparent)
    a = np.asarray(her.image(her.texture_image(iris))).astype(float)
    rgb = a[..., :3] / 255
    sat = rgb.max(-1) - rgb.min(-1)
    sel = (a[..., 3] > 200) & (sat > 0.12)
    eye = np.median(a[sel][:, :3], 0) if sel.any() else np.array([110, 70, 45.0])
    return tone, eye


def recolour_hair(im: Image.Image, tone: np.ndarray) -> Image.Image:
    a = np.asarray(im).astype(float)
    rgb = a[..., :3] / 255
    sat = rgb.max(-1) - rgb.min(-1)
    lum = a[..., :3].mean(-1)
    hairy = (a[..., 3] > 30) & (sat < 0.25)                 # white/lavender strands (not the skin-tone patch)
    mean = lum[hairy].mean()
    k = np.clip(lum / mean, 0, 3) ** 0.85
    new = np.clip(tone * k[..., None], 0, 255)
    a[..., :3] = np.where(hairy[..., None], new, a[..., :3])
    return Image.fromarray(a.astype(np.uint8), "RGBA")


def recolour_irises(im: Image.Image, eye: np.ndarray) -> Image.Image:
    a = np.asarray(im).astype(float)
    rgb = a[..., :3] / 255
    mx, mn = rgb.max(-1), rgb.min(-1)
    sat = (mx - mn) / np.maximum(mx, 1e-6)
    # hue of every pixel (vectorised colorsys)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    d = np.maximum(mx - mn, 1e-6)
    h = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60
    iris = (a[..., 3] > 30) & (sat > 0.10) & (h > 195) & (h < 300)   # blue to violet; skin and blush are red-orange
    lum = rgb.mean(-1)
    ref = lum[iris].mean() if iris.any() else 0.5
    k = np.clip(lum / ref, 0, 2.5) ** 0.9
    new = np.clip(eye * k[..., None], 0, 255)
    a[..., :3] = np.where(iris[..., None], new, a[..., :3])
    return Image.fromarray(a.astype(np.uint8), "RGBA")


def main():
    tone, eye = her_colours()
    print("her hair", tone.round(), "eyes", eye.round(), "hsv", [round(x, 2) for x in colorsys.rgb_to_hsv(*(eye / 255))])
    lily = Glb(SRC)
    mats = lily.g["materials"]
    hair_img = lily.texture_image(next(m for m in mats if m["name"].startswith("hair01")))
    face_img = lily.texture_image(next(m for m in mats if m["name"] == "face_mtoon"))
    lily.replace_image(hair_img, recolour_hair(lily.image(hair_img), tone))
    lily.replace_image(face_img, recolour_irises(lily.image(face_img), eye))
    for mp in lily.g["extensions"]["VRM"]["materialProperties"]:
        if mp["name"].startswith("hair"):
            v = mp["vectorProperties"]
            v["_ShadeColor"] = [0.72, 0.70, 0.70, 1]           # shadows a little darker, no purple
            v["_RimColor"] = [0.25, 0.22, 0.22, 1]             # a faint warm rim instead of the blue glow
    meta = lily.g["extensions"]["VRM"]["meta"]
    meta["title"] = "Sanae (from Alice Lily by 今天来点蒸汽波)"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    lily.save(OUT)
    print("wrote", OUT, OUT.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
