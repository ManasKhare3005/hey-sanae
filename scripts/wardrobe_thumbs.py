r"""Picture cards for her wardrobe: renders her (headless, from the built page) in every hairstyle and
outfit in her model -> dashboard/public/wardrobe/<kind>_<name>.png (and dist/, when built).

    .venv\Scripts\python scripts\wardrobe_thumbs.py        (after npm run build)
"""
import functools
import http.server
import io
import shutil
import threading
from pathlib import Path

from urllib.parse import quote

import yaml
from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dashboard" / "dist"
OUT = ROOT / "dashboard" / "public" / "wardrobe"
MODEL = (yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")).get("avatar") or {}).get("model") or "avatar/sanae.vrm"
SIZE = 256
# crop boxes on a 420x560 render (fractions): hair = her head, outfit = head to knees
CROP = {"hair": (0.18, 0.0, 0.82, 0.48), "outfit": (0.08, 0.04, 0.92, 1.0), "extra": (0.18, 0.0, 0.82, 0.48)}


def main():
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(DIST))
    h.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        pg = b.new_page(viewport={"width": 420, "height": 560})
        pg.route_web_socket("**/*", lambda ws: ws.send('{"type":"hello","state":{"gpu":{"asleep":false}}}'))
        pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/avatar.html?scale=1&frame=full&look=3d"
                + "&season=0&model=" + quote(MODEL, safe=""))
        pg.wait_for_function("() => window.sanaeAvatar && window.sanaeAvatar.closet()", timeout=60000)
        pg.wait_for_timeout(3000)
        closet = pg.evaluate("() => window.sanaeAvatar.closet()")
        for kind, names in closet.items():
            for name in names:
                pg.evaluate(f"() => {{ window.sanaeAvatar.wear('{kind}', '{name}'); window.sanaeAvatar.morph('EYE_Close', 0); }}")
                pg.wait_for_timeout(2500)
                shot = Image.open(io.BytesIO(pg.screenshot(omit_background=True))).convert("RGBA")
                x0, y0, x1, y1 = CROP[kind]
                W, H = shot.size
                card = shot.crop((int(x0 * W), int(y0 * H), int(x1 * W), int(y1 * H)))
                card.thumbnail((SIZE, SIZE), Image.LANCZOS)
                sq = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
                sq.paste(card, ((SIZE - card.width) // 2, (SIZE - card.height) // 2))
                f = OUT / f"{kind}_{name}.png"
                sq.save(f)
                if (DIST / "wardrobe").exists() or DIST.exists():
                    (DIST / "wardrobe").mkdir(exist_ok=True)
                    shutil.copy(f, DIST / "wardrobe" / f.name)
                print("card", f.name, flush=True)
            pg.evaluate(f"() => window.sanaeAvatar.wear('{kind}', '{names[0]}')")
        b.close()


if __name__ == "__main__":
    main()
