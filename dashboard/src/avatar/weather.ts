/**
 * The weather in her room (her own screen), from today's weather where you live (api.weather):
 *   hot (88°F and up): now and then she fans herself with her hand, or a sweat drop slides down by her face
 *   a cold morning (under 50°F, 5-11 AM): she hugs her arms round herself with a little shiver
 *   rain / snow: it falls past her window (a storm flashes now and then); at the window she watches it, smiling
 *   wind: her hair moves more (most when she's at the window)
 * All silent and cheap (a gesture every few minutes, a small 2D layer behind the window). The rare spoken
 * line about the weather is Sanae's own (sanae/weathertalk.py).
 */
import * as THREE from "three";
import type { Behaviour } from "./behaviour";
import { ARM_BONES, GESTURES, type GestureName } from "./gesture";
import type { HairAir } from "./hair";
import type { Weather } from "./mind";
import type { Motion } from "./motion";
import type { Roamer } from "./roam";

export const RAINY = (c?: number) => c !== undefined && ((c >= 51 && c <= 67) || (c >= 80 && c <= 82) || c >= 95);
export const SNOWY = (c?: number) => c !== undefined && ((c >= 71 && c <= 77) || c === 85 || c === 86);
const STORM = (c?: number) => c !== undefined && c >= 95;
const rand = (a: number, b: number) => a + Math.random() * (b - a);

export type Feel = { hot: boolean; coldMorning: boolean; rain: boolean; snow: boolean; storm: boolean; wind: number };

/** What today's weather means for her (temperatures in °F; wind 0..1, 1 = a gale of 40 mph or more). */
export function feel(w: Weather, now: Date): Feel {
  const t = w?.now ?? w?.high;
  const f = t === undefined || t === null ? undefined : w?.unit === "celsius" ? t * 9 / 5 + 32 : t;
  const mph = w?.wind === undefined || w?.wind === null ? 0 : w?.unit === "celsius" ? w.wind / 1.609 : w.wind;
  const h = now.getHours();
  return {
    hot: f !== undefined && f >= 88,
    coldMorning: f !== undefined && f < 50 && h >= 5 && h < 11,
    rain: RAINY(w?.code), snow: SNOWY(w?.code), storm: STORM(w?.code),
    wind: Math.max(0, Math.min(1, (mph - 8) / 32)),
  };
}

type Deps = {
  roamer: Roamer; motion: Motion; behaviour: Behaviour; camera: THREE.Camera; scene: THREE.Scene;
  hair: HairAir | null; weather: () => Weather; now: () => Date;
  talking: () => boolean; sleeping: () => boolean;
};

export class WeatherMood {
  private next = rand(40, 90);                     // seconds until she may react
  private t = 0;
  private arms = 0;                                // her arms handed from the clip to the gesture (sitting)
  private armsUntil = -1;
  private drop: THREE.Sprite;
  private dropAt = -99;
  private glass: Glass;
  private smiledAt = -99;
  /** for checks: what she last did */
  last = "";

  constructor(private d: Deps) {
    this.drop = new THREE.Sprite(new THREE.SpriteMaterial({ map: dropTexture(), transparent: true, depthTest: false, opacity: 0 }));
    this.drop.scale.set(0.028, 0.04, 1);
    this.drop.renderOrder = 20;
    this.drop.visible = false;
    d.scene.add(this.drop);
    this.glass = new Glass();
  }

  /** Every frame. */
  update(dt: number) {
    this.t += dt;
    const { roamer: r, behaviour: b } = this.d;
    const f = feel(this.d.weather(), this.d.now());
    const atWindow = r.state === "lean" || r.place === "window";
    if (this.d.hair) this.d.hair.wind = f.wind * (atWindow ? 1 : 0.3);
    this.glass.update(dt, f);
    // rain or snow outside: at the window she's happy watching it
    if (atWindow && (f.rain || f.snow) && !this.d.talking() && this.t - this.smiledAt > 2) {
      b.setEmotion("happy", 3000);
      this.smiledAt = this.t;
    }
    this.sweat();
    this.armsBack(dt);
    if (this.t < this.next) return;
    this.next = this.t + rand(120, 300);
    if (this.d.talking() || this.d.sleeping() || b.gesturing) return;
    if (r.state !== "stand" && r.state !== "sit") return;              // not while walking, lying, at the sill
    if (f.hot) this.react(Math.random() < 0.55 ? "fan" : "sweat");
    else if (f.coldMorning) this.react("hug");
  }

  /** For checks too: "fan" | "hug" | "sweat". */
  react(what: "fan" | "hug" | "sweat") {
    this.last = what;
    if (what === "sweat") { this.dropAt = this.t; return; }
    const name = what as GestureName;
    // sitting (or any clip): the clip lets go of her arms while the gesture plays
    if (this.d.motion.active) { this.arms = 1; this.armsUntil = this.t + GESTURES[name].dur + 0.3; }
    this.d.behaviour.gesture(name);
  }

  private armsBack(dt: number) {
    if (this.armsUntil < 0) return;
    if (this.t > this.armsUntil) this.arms = Math.max(0, this.arms - dt / 0.7);
    const rel = this.d.motion.release;
    for (const bone of ARM_BONES) {
      if (this.arms > 0) rel[bone] = this.arms;
      else delete rel[bone];
    }
    if (this.arms <= 0) this.armsUntil = -1;
  }

  /** The sweat drop: beside her face (toward you), sliding down and fading. */
  private sweat() {
    const age = this.t - this.dropAt;
    const on = age < 2.2;
    this.drop.visible = on;
    if (!on) return;
    const head = this.d.roamer.head;
    const right = new THREE.Vector3(1, 0, 0).applyQuaternion(this.d.camera.quaternion);
    const toCam = new THREE.Vector3().subVectors(this.d.camera.position, head).normalize();
    this.drop.position.copy(head).addScaledVector(right, 0.085).addScaledVector(toCam, 0.08);
    this.drop.position.y += 0.1 - Math.min(1, age / 1.6) * 0.045;
    (this.drop.material as THREE.SpriteMaterial).opacity = Math.min(1, age / 0.25) * Math.min(1, (2.2 - age) / 0.5);
  }
}

/** A little anime sweat drop: pale blue, white highlight, dark outline. */
function dropTexture(): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 64; c.height = 96;
  const x = c.getContext("2d")!;
  x.beginPath();
  x.moveTo(32, 6);
  x.bezierCurveTo(40, 30, 56, 48, 56, 66);
  x.arc(32, 66, 24, 0, Math.PI);
  x.bezierCurveTo(8, 48, 24, 30, 32, 6);
  x.closePath();
  x.fillStyle = "#bfe6ff";
  x.fill();
  x.lineWidth = 4;
  x.strokeStyle = "#4a90c8";
  x.stroke();
  x.fillStyle = "rgba(255,255,255,0.9)";
  x.beginPath();
  x.ellipse(24, 62, 5, 9, -0.4, 0, Math.PI * 2);
  x.fill();
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/** Rain / snow falling past her window: a 2D layer between the sky and the room (seen only through the
 *  window's glass), drawn ~20 times a second while it's needed, hidden otherwise. */
class Glass {
  private c = document.createElement("canvas");
  private x: CanvasRenderingContext2D;
  private drops: { x: number; y: number; v: number; l: number }[] = [];
  private acc = 0;
  private flash = 0;

  constructor() {
    this.c.width = 384;
    this.c.height = 384;
    Object.assign(this.c.style, { position: "fixed", inset: "0", width: "100vw", height: "100vh", zIndex: "1", pointerEvents: "none", display: "none" });
    document.body.prepend(this.c);
    this.x = this.c.getContext("2d")!;
    for (let i = 0; i < 260; i++) this.drops.push({ x: Math.random(), y: Math.random(), v: rand(0.8, 1.3), l: rand(0.6, 1.2) });
  }

  update(dt: number, f: Feel) {
    const on = f.rain || f.snow;
    this.c.style.display = on ? "block" : "none";
    if (!on) return;
    this.acc += dt;
    if (this.acc < 0.05) return;
    const step = this.acc;
    this.acc = 0;
    const { x, c } = this;
    const W = c.width, H = c.height;
    x.clearRect(0, 0, W, H);
    x.fillStyle = f.storm ? "rgba(70,76,90,0.72)" : f.snow ? "rgba(200,205,212,0.6)" : "rgba(140,148,160,0.62)";   // grey sky
    x.fillRect(0, 0, W, H);
    const slant = 0.08 + f.wind * 0.35;
    if (f.snow) {
      x.fillStyle = "rgba(255,255,255,0.85)";
      for (const p of this.drops) {
        p.y += step * 0.09 * p.v;
        p.x += step * (0.02 * Math.sin(p.y * 12 + p.l * 7) + f.wind * 0.08);
        if (p.y > 1) { p.y -= 1; p.x = Math.random(); }
        if (p.x > 1) p.x -= 1;
        x.beginPath(); x.arc(p.x * W, p.y * H, 0.5 + 0.7 * p.l, 0, Math.PI * 2); x.fill();
      }
    } else {
      x.strokeStyle = "rgba(235,240,250,0.7)";
      x.lineWidth = 1;
      x.beginPath();
      for (const p of this.drops) {
        p.y += step * 1.6 * p.v;
        p.x += step * 1.6 * p.v * slant;
        if (p.y > 1) { p.y -= 1; p.x = Math.random() - slant * 0.5; }
        if (p.x > 1) p.x -= 1;
        const len = 0.07 * p.l;
        x.moveTo(p.x * W, p.y * H);
        x.lineTo((p.x - len * slant) * W, (p.y - len) * H);
      }
      x.stroke();
    }
    if (f.storm) {                                     // lightning: a flash every half a minute or so
      if (this.flash <= 0 && Math.random() < step / 30) this.flash = 0.35;
      if (this.flash > 0) {
        this.flash -= step;
        x.fillStyle = `rgba(255,255,255,${Math.max(0, this.flash) * 2})`;
        x.fillRect(0, 0, W, H);
      }
    }
  }
}
