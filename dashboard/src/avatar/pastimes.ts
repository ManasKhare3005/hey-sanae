/**
 * Things she does on the sofa (her own screen): reading a book or sketching, plus a stretch now and then.
 *   read     an open book in both hands, eyes on the page; a page turns every so often
 *   draw     a sketchbook in her left hand, a pencil in her right; the sketch on the page fills in as she goes
 *   stretch  arms up over her head (after waking up, getting up after a long sit, sometimes just because)
 * The props follow her hands every frame (no fixed attachment to tune per pose), and while a clip like
 * sit_idle plays, the clip lets go of her arms (and partly her head) so the pose can show.
 */
import * as THREE from "three";
import type { VRM } from "@pixiv/three-vrm";
import type { Behaviour } from "./behaviour";
import { ARM_BONES, GESTURES } from "./gesture";
import type { Motion } from "./motion";

export type Pastime = "read" | "draw";
const HEAD = { neck: 0.6, head: 0.75 };

export class Pastimes {
  now: Pastime | null = null;
  private book: THREE.Group;
  private page: THREE.Mesh;
  private pad: THREE.Group;
  private sketch: Sketch;
  private pencil: THREE.Group;
  private show = 0;                       // props fade in / out with the pose (0..1)
  private release = 0;                    // how much the clip lets go of her arms
  private releaseUntil = -1;              // stretch: until then (seconds of t), then back to the clip
  private owned = false;                  // motion.release has our entries
  private headW = { neck: -1, head: -1 };
  private t = 0;
  private nextPage = 8;
  private turning = -1;

  constructor(private vrm: VRM, private motion: Motion, private behaviour: Behaviour, scene: THREE.Scene) {
    const cover = new THREE.MeshStandardMaterial({ color: 0x7a3b45, roughness: 0.8 });
    const paper = new THREE.MeshStandardMaterial({ map: linesTexture(), roughness: 0.95 });
    this.book = new THREE.Group();
    for (const side of [-1, 1]) {        // an open book: two halves at a shallow V, pages on a cover
      const half = new THREE.Group();
      const c = new THREE.Mesh(new THREE.BoxGeometry(0.105, 0.15, 0.004), cover);
      const p = new THREE.Mesh(new THREE.BoxGeometry(0.098, 0.142, 0.012), paper);
      c.position.set(side * 0.0525, 0, -0.004);
      p.position.set(side * 0.05, 0, 0.004);
      half.add(c, p);
      half.rotation.y = -side * 0.22;
      this.book.add(half);
    }
    this.page = new THREE.Mesh(new THREE.PlaneGeometry(0.096, 0.14).translate(0.048, 0, 0), new THREE.MeshStandardMaterial({ map: linesTexture(), side: THREE.DoubleSide, roughness: 0.95 }));
    this.page.position.z = 0.011;
    this.page.visible = false;
    this.book.add(this.page);
    this.sketch = new Sketch();
    this.pad = new THREE.Group();
    const board = new THREE.Mesh(new THREE.BoxGeometry(0.21, 0.15, 0.008), new THREE.MeshStandardMaterial({ color: 0x3d3a36, roughness: 0.9 }));
    const sheet = new THREE.Mesh(new THREE.PlaneGeometry(0.2, 0.14), new THREE.MeshStandardMaterial({ map: this.sketch.texture, roughness: 0.95 }));
    sheet.position.z = 0.0045;
    this.pad.add(board, sheet);
    this.pencil = new THREE.Group();
    const wood = new THREE.Mesh(new THREE.CylinderGeometry(0.0035, 0.0035, 0.11, 6), new THREE.MeshStandardMaterial({ color: 0xe8b23a }));
    const tip = new THREE.Mesh(new THREE.ConeGeometry(0.0035, 0.014, 6), new THREE.MeshStandardMaterial({ color: 0x2b2b2b }));
    tip.position.y = -0.062;
    tip.rotation.x = Math.PI;
    this.pencil.add(wood, tip);
    for (const o of [this.book, this.pad, this.pencil]) {
      o.visible = false;
      o.traverse((m) => { (m as THREE.Mesh).castShadow = true; });
      scene.add(o);
    }
  }

  /** Start reading or sketching (she should be sitting). */
  start(what: Pastime) {
    if (this.now === what) return;
    if (this.now) this.behaviour.release(this.now);
    this.now = what;
    if (what === "draw") this.sketch.begin();
    this.behaviour.gesture(what);
  }

  /** Put it away (talking, getting up, going to sleep). */
  stop() {
    if (!this.now) return;
    this.behaviour.release(this.now);
    this.now = null;
  }

  /** A stretch: standing it's just the gesture; sitting, the clip lets go of her arms for it. */
  stretch() {
    this.stop();
    this.behaviour.gesture("stretch");
    this.releaseUntil = this.t + GESTURES.stretch.dur + 0.4;
  }

  /** Where her eyes go while she's at it (the page), or null. */
  get lookAt(): THREE.Vector3 | null {
    if (!this.now || this.show < 0.5) return null;
    return (this.now === "read" ? this.book : this.pad).position.clone();
  }

  update(dt: number) {
    this.t += dt;
    const want = this.now ? 1 : 0;
    this.show += (want - this.show) * Math.min(1, dt * 2.5);
    // the clip hands over her arms (and partly her head) while a pose plays, and takes them back after
    const hold = this.now !== null || this.t < this.releaseUntil;
    this.release = Math.max(0, Math.min(1, this.release + (hold ? dt : -dt) / 0.7));
    const rel = this.motion.release;
    if (this.release > 0) {
      for (const b of ARM_BONES) rel[b] = this.release;
      if (hold) {                                       // her head: only while she's at it
        rel.neck = this.headW.neck = HEAD.neck * this.release;
        rel.head = this.headW.head = HEAD.head * this.release;
      } else {                                          // putting it away: give it back (unless talking set its own)
        if (rel.neck === this.headW.neck) delete rel.neck;
        if (rel.head === this.headW.head) delete rel.head;
      }
      this.owned = true;
    } else if (this.owned) {
      for (const b of ARM_BONES) delete rel[b];
      this.owned = false;
    }
    const vis = this.show > 0.25;
    const reading = vis && (this.now === "read" || (!this.now && this.book.visible));
    const drawing = vis && (this.now === "draw" || (!this.now && this.pad.visible));
    this.book.visible = reading;
    this.pad.visible = this.pencil.visible = drawing;
    if (!vis) { this.book.visible = this.pad.visible = this.pencil.visible = false; return; }
    const h = this.vrm.humanoid;
    const node = (b: string) => h.getRawBoneNode(b as never) ?? h.getNormalizedBoneNode(b as never);
    const at = (b: string) => (node(b) ?? node(b === "upperChest" ? "chest" : "hips"))!.getWorldPosition(new THREE.Vector3());   // upperChest is optional in VRM
    const head = at("head").add(new THREE.Vector3(0, 0.06, 0));
    const lh = at("leftHand"), rh = at("rightHand");
    if (reading) {
      // between her hands, a little toward her fingers, facing her eyes
      const mid = lh.clone().add(rh).multiplyScalar(0.5);
      const out = mid.clone().sub(at("upperChest")).setY(0).normalize();
      this.book.position.copy(mid).addScaledVector(out, 0.03).add(new THREE.Vector3(0, 0.03, 0));
      this.book.lookAt(head);
      this.pageTurn(dt);
    }
    if (drawing) {
      // held in her left hand, reaching under her right: between them, nearer the left
      const base = lh.clone().lerp(rh, 0.35);
      const out = base.clone().sub(at("upperChest")).setY(0).normalize();
      this.pad.position.copy(base).addScaledVector(out, 0.03).add(new THREE.Vector3(0, -0.015, 0));
      this.pad.lookAt(head);
      this.pad.rotateX(-0.2);                                   // tilted back a little, like a sketchbook
      // the pencil in her right hand, pointing down at the page
      this.pencil.position.copy(rh).add(new THREE.Vector3(0, -0.01, 0));
      const toPad = this.pad.position.clone().add(new THREE.Vector3(0, -0.03, 0)).sub(rh).normalize();
      this.pencil.quaternion.setFromUnitVectors(new THREE.Vector3(0, -1, 0), toPad);
      if (this.now === "draw") this.sketch.update(dt);
    }
  }

  private pageTurn(dt: number) {
    if (this.turning < 0 && this.t > this.nextPage) { this.turning = 0; this.page.visible = true; }
    if (this.turning >= 0) {
      this.turning += dt / 0.9;
      this.page.rotation.y = -Math.PI * Math.min(1, this.turning) * 0.92;
      if (this.turning >= 1) { this.turning = -1; this.page.visible = false; this.nextPage = this.t + 12 + Math.random() * 20; }
    }
  }
}

/** Faint printed lines on a page. */
function linesTexture(): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 128; c.height = 180;
  const x = c.getContext("2d")!;
  x.fillStyle = "#f4efe4";
  x.fillRect(0, 0, 128, 180);
  x.fillStyle = "rgba(60,50,40,0.35)";
  for (let y = 18; y < 166; y += 7) x.fillRect(12, y, 104 - (y % 5) * 6, 2);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/** Her sketch: a small drawing (a cat, a flower, a cup, a little house...) drawn stroke by stroke. */
class Sketch {
  readonly texture: THREE.CanvasTexture;
  private c = document.createElement("canvas");
  private x: CanvasRenderingContext2D;
  private strokes: [number, number][][] = [];
  private done = 0;                       // points drawn so far
  private acc = 0;

  constructor() {
    this.c.width = 256; this.c.height = 180;
    this.x = this.c.getContext("2d")!;
    this.texture = new THREE.CanvasTexture(this.c);
    this.texture.colorSpace = THREE.SRGBColorSpace;
    this.begin();
  }

  begin() {
    const x = this.x;
    x.fillStyle = "#fbf8f1";
    x.fillRect(0, 0, 256, 180);
    this.strokes = DRAWINGS[Math.floor(Math.random() * DRAWINGS.length)]();
    this.done = 0;
    this.texture.needsUpdate = true;
  }

  update(dt: number) {
    this.acc += dt;
    if (this.acc < 0.25) return;                           // a few points every quarter second
    this.acc = 0;
    const all = this.strokes.flatMap((s, i) => s.map((p, j) => ({ p, first: j === 0, i })));
    if (this.done >= all.length) return;
    const x = this.x;
    x.strokeStyle = "rgba(40,36,34,0.85)";
    x.lineWidth = 2;
    x.lineCap = "round";
    for (let n = 0; n < 3 && this.done < all.length; n++, this.done++) {
      const cur = all[this.done];
      if (cur.first) continue;
      const prev = all[this.done - 1];
      x.beginPath();
      x.moveTo(prev.p[0], prev.p[1]);
      x.lineTo(cur.p[0], cur.p[1]);
      x.stroke();
    }
    this.texture.needsUpdate = true;
  }
}

const ring = (cx: number, cy: number, rx: number, ry: number, n = 18, a0 = 0, a1 = Math.PI * 2): [number, number][] =>
  Array.from({ length: n + 1 }, (_, i) => { const a = a0 + (a1 - a0) * i / n; return [cx + rx * Math.cos(a), cy + ry * Math.sin(a)]; });
const wob = (s: number[][]): [number, number][] => s.map(([x, y]) => [x + (Math.random() - 0.5) * 1.6, y + (Math.random() - 0.5) * 1.6] as [number, number]);

const DRAWINGS: (() => [number, number][][])[] = [
  () => [ring(128, 100, 42, 36), [[96, 76], [100, 44], [116, 68]], [[140, 68], [156, 44], [160, 76]],     // a cat
          ring(112, 96, 4, 4, 8), ring(144, 96, 4, 4, 8), [[124, 108], [128, 112], [132, 108]],
          [[86, 106], [62, 100]], [[86, 112], [62, 116]], [[170, 106], [194, 100]], [[170, 112], [194, 116]]].map(wob),
  () => [ring(128, 70, 14, 14), ...[0, 1, 2, 3, 4, 5].map((k) => ring(128 + 26 * Math.cos(k * 1.047), 70 + 26 * Math.sin(k * 1.047), 13, 13, 12)),
         [[128, 96], [126, 130], [128, 168]], [[127, 140], [104, 126], [127, 134]], [[128, 150], [152, 136], [128, 146]]].map(wob),   // a flower
  () => [[[80, 70], [86, 150], [160, 150], [166, 70], [80, 70]], ring(176, 104, 18, 22, 12, -1.4, 1.4),     // a cup of tea
         [[104, 56], [100, 40], [108, 26]], [[124, 56], [120, 38], [128, 22]], [[144, 56], [140, 40], [148, 26]], [[64, 156], [184, 156]]].map(wob),
  () => [[[70, 160], [70, 96], [186, 96], [186, 160], [70, 160]], [[60, 100], [128, 44], [196, 100]],        // a little house
         [[112, 160], [112, 124], [140, 124], [140, 160]], [[80, 110], [104, 110], [104, 128], [80, 128], [80, 110]],
         [[154, 110], [176, 110], [176, 128], [154, 128], [154, 110]], [[160, 70], [160, 50], [172, 50], [172, 80]]].map(wob),
];
