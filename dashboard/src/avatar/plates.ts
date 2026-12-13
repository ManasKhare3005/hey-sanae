/**
 * Her realistic room: renders made in Blender (scripts/room/build_room.py) from exactly her screen's
 * camera, at four times of day, shown behind her and cross-faded by the real sun height. The window
 * in them is see-through: the live sky (paintSky) sits behind it. Costs a few images, no 3D work.
 * Layers, back to front: sky canvas (in the window) -> room pictures -> her (the WebGL canvas).
 */
import * as THREE from "three";
import { paintSky, sunElevation } from "./room";

export const TIMES = ["day", "golden", "evening", "night"] as const;
type Time = (typeof TIMES)[number];
// where the window is in the pictures (fractions of the screen, side "left"); a little margin around it
const WINDOW = { left: 0.48, top: 0.22, right: 0.812, bottom: 0.622 };

/** How much of each picture shows for a sun height (degrees): they blend into each other. */
export function weights(elev: number): Record<Time, number> {
  const clamp = (v: number) => Math.max(0, Math.min(1, v));
  const golden = elev >= 14 ? 0 : elev >= 6 ? 1 - (elev - 6) / 8 : elev >= -1 ? 1 : clamp((elev + 6) / 5);
  const day = clamp((elev - 6) / 8);
  const evening = elev >= -1 ? 0 : elev >= -6 ? 1 - clamp((elev + 6) / 5) : clamp((elev + 14) / 8);
  const night = clamp((-6 - elev) / 8);
  const sum = day + golden + evening + night || 1;
  return { day: day / sum, golden: golden / sum, evening: evening / sum, night: night / sum };
}

/** Light on her to match the room: [ambient colour, ambient strength, key colour, key strength, key position]. */
export function herLight(w: Record<Time, number>): [THREE.Color, number, THREE.Color, number, THREE.Vector3] {
  const dark = w.evening + w.night;
  const ambient = new THREE.Color(1, 1, 1).lerp(new THREE.Color(1, 0.82, 0.66), dark + 0.5 * w.golden);
  const key = new THREE.Color(1, 1, 1).lerp(new THREE.Color(1, 0.74, 0.5), dark + 0.6 * w.golden);
  // daytime: soft light from the front; at night the lamp on her right (the screen's left) lights her
  const pos = new THREE.Vector3(0.6, 1.8, 2.2).lerp(new THREE.Vector3(-1.4, 1.7, 1.2), dark);
  return [ambient, 0.9 - 0.3 * dark, key, 1.6 - 0.5 * dark, pos];
}

export class Plates {
  private sky = document.createElement("canvas");
  private imgs: Record<Time, HTMLImageElement>;
  private stars: [number, number, number][] = [];

  private constructor(imgs: Record<Time, HTMLImageElement>, mirror: boolean, private lat: number,
                      private lon: number) {
    this.imgs = imgs;
    for (let i = 0; i < 90; i++) this.stars.push([Math.random(), Math.random() * 0.75, 0.4 + Math.random() * 0.8]);
    const flip = mirror ? "scaleX(-1)" : "";
    // the sky only where the window is (mirrored with the pictures on the other side of the laptop)
    const l = mirror ? 1 - WINDOW.right : WINDOW.left;
    Object.assign(this.sky.style, {
      position: "fixed", left: `${l * 100}vw`, top: `${WINDOW.top * 100}vh`, zIndex: "0",
      width: `${(WINDOW.right - WINDOW.left) * 100}vw`, height: `${(WINDOW.bottom - WINDOW.top) * 100}vh`, transform: flip,
    });
    this.sky.width = 512;
    this.sky.height = 512;
    document.body.prepend(this.sky);
    for (const t of TIMES) {
      Object.assign(imgs[t].style, {
        position: "fixed", inset: "0", width: "100vw", height: "100vh", zIndex: "1", objectFit: "fill",
        transform: flip, transition: "opacity 20s linear", opacity: "0", pointerEvents: "none",
      });
      this.sky.after(imgs[t]);
    }
  }

  /** The pictures, if they were rendered (else null: the page keeps the simple 3D room). */
  static async load(base: string, mirror: boolean, lat: number, lon: number): Promise<Plates | null> {
    const imgs = {} as Record<Time, HTMLImageElement>;
    try {
      await Promise.all(TIMES.map((t) => new Promise<void>((ok, fail) => {
        const img = new Image();
        img.onload = () => ok();
        img.onerror = () => fail(new Error(t));
        img.src = `${base}/${t}.png`;
        imgs[t] = img;
      })));
    } catch {
      return null;
    }
    return new Plates(imgs, mirror, lat, lon);
  }

  /** Every minute: the right picture(s) for the sun, the sky behind the window, her light. */
  update(now: Date, lights: { ambient: THREE.AmbientLight; key: THREE.DirectionalLight }) {
    const elev = sunElevation(now, this.lat, this.lon);
    const w = weights(elev);
    for (const t of TIMES) this.imgs[t].style.opacity = String(w[t]);
    paintSky(this.sky, now, elev, this.stars);
    const [ac, ai, kc, ki, kp] = herLight(w);
    lights.ambient.color.copy(ac);
    lights.ambient.intensity = ai;
    lights.key.color.copy(kc);
    lights.key.intensity = ki;
    lights.key.position.copy(kp);
  }
}
