/**
 * Her body animations: walking, sitting down, lying on the sofa, leaning on the window sill...
 * Clips are baked by scripts/sanae3d/anims.py (Quaternius' Universal Animation Library, CC0) into
 * anims/<name>.json: per VRM bone, a quaternion per frame in the page's VRM 0.x convention (main.ts
 * mirrors them for a VRM 1.0 model like her other poses), and the hips position relative to the hips
 * height. The player runs after Behaviour each frame and overwrites the bones its clip moves; a
 * `release` set hands some back (her arms while she talks standing, her head so she can look at you).
 * Switching clips cross-fades from whatever pose she's in, so nothing ever snaps.
 */
import * as THREE from "three";
import type { VRM } from "@pixiv/three-vrm";

export type Clip = {
  fps: number; length: number; loop: boolean; frames: number; speed?: number;
  bones: Record<string, number[][]>; hips: number[][];
};

const q1 = new THREE.Quaternion();
const q2 = new THREE.Quaternion();

export class Motion {
  private clips = new Map<string, Clip>();
  private loading = new Map<string, Promise<Clip | null>>();
  name: string | null = null;
  private clip: Clip | null = null;
  time = 0;
  rate = 1;
  /** -1 plays the clip backwards (lying down = getting up, reversed) */
  dir = 1;
  private from = new Map<string, THREE.Quaternion>();
  private fromHips = new THREE.Vector3();
  private fade = 0;
  private fadeLen = 0.35;
  /** bones the clip leaves to Behaviour (weight 0..1 each) */
  release: Partial<Record<string, number>> = {};
  /** her hips height in metres (normalized rest pose): clips store hips positions relative to it */
  readonly hipsHeight: number;
  private restHips = new THREE.Vector3();
  private flip: number;
  /** extra turns on top of the clip, per bone (local x, y, z radians, VRM 0.x convention), faded with `extraW` */
  extra: Partial<Record<string, [number, number, number]>> = {};
  extraW = 0;
  /** use the clip's fingers too (off: Behaviour's relaxed hands) */
  fingers = false;
  /** the clip only moves her upper body; legs and hips keep her own straight stance (the library's
   *  standing clips stand wide and bow-legged on her) */
  upperOnly = false;
  private settled = true;                                   // no clip and fully faded back
  /** finished a one-shot clip (held on its last frame) */
  done = false;

  constructor(private vrm: VRM, private base = "anims") {
    const hips = vrm.humanoid.getNormalizedBoneNode("hips")!;
    this.restHips.copy(hips.position);
    vrm.scene.updateMatrixWorld(true);
    this.hipsHeight = hips.getWorldPosition(new THREE.Vector3()).y - vrm.scene.getWorldPosition(new THREE.Vector3()).y || 0.85;
    // clip hips positions are stored facing -Z (VRM 0.x); a VRM 1.0 model faces +Z and main.ts only mirrors rotations
    this.flip = vrm.meta?.metaVersion === "1" ? -1 : 1;
  }

  async load(name: string): Promise<Clip | null> {
    if (this.clips.has(name)) return this.clips.get(name)!;
    if (!this.loading.has(name)) {
      this.loading.set(name, fetch(`${this.base}/${name}.json`).then((r) => (r.ok ? r.json() : null))
        .then((c: Clip | null) => { if (c) this.clips.set(name, c); return c; }).catch(() => null));
    }
    return this.loading.get(name)!;
  }

  has(name: string) { return this.clips.has(name); }
  get(name: string) { return this.clips.get(name) ?? null; }

  /** Walking speed of a clip in m/s for her size (0 for clips that stay put). */
  speed(name: string): number { return (this.clips.get(name)?.speed ?? 0) * this.hipsHeight; }

  /** Seconds a clip lasts (at rate 1). */
  length(name: string): number { return this.clips.get(name)?.length ?? 0; }

  /** Start a clip (it must be loaded). fade = cross-fade seconds from the current pose. */
  play(name: string, opts: { fade?: number; dir?: 1 | -1; rate?: number; at?: number } = {}) {
    const c = this.clips.get(name);
    if (!c) return false;
    if (this.name === name && !opts.at && (opts.dir ?? 1) === this.dir && c.loop) return true;   // already on
    this.snapshot();
    this.name = name;
    this.clip = c;
    this.dir = opts.dir ?? 1;
    this.rate = opts.rate ?? 1;
    this.time = opts.at ?? (this.dir === 1 ? 0 : c.length);
    this.upperOnly = UPPER_ONLY.has(name);
    this.fingers = CLIP_FINGERS.has(name);
    this.fade = 0;
    this.fadeLen = opts.fade ?? 0.35;
    this.done = false;
    return true;
  }

  /** Let Behaviour have the body again (cross-fading out). */
  stop(fade = 0.4) {
    if (!this.clip) return;
    this.snapshot();
    this.clip = null;
    this.name = null;
    this.settled = false;
    this.fade = 0;
    this.fadeLen = fade;
  }

  get active() { return this.clip !== null || this.fade < this.fadeLen; }

  /** Fraction of a one-shot clip played (0..1). */
  get progress() {
    if (!this.clip) return 1;
    const p = this.time / this.clip.length;
    return this.dir === 1 ? p : 1 - p;
  }

  private snapshot() {
    const h = this.vrm.humanoid;
    this.from.clear();
    for (const name of Object.keys(h.humanBones)) {
      const n = h.getNormalizedBoneNode(name as never);
      if (n) this.from.set(name, n.quaternion.clone());
    }
    const hips = h.getNormalizedBoneNode("hips");
    if (hips) this.fromHips.copy(hips.position);
  }

  /** After Behaviour.update, before vrm.update. */
  update(dt: number) {
    const h = this.vrm.humanoid;
    const c = this.clip;
    this.fade = Math.min(this.fadeLen, this.fade + dt);
    const w = this.fadeLen > 0 ? smooth(this.fade / this.fadeLen) : 1;
    if (!c) {
      // fading back to Behaviour: blend the old pose into what Behaviour just set. Behaviour never poses
      // her legs or hips, so those go back to her straight rest stance (else she froze mid-stride)
      if (this.settled) return;
      for (const [name, from] of this.from) {
        const n = h.getNormalizedBoneNode(name as never);
        if (!n) continue;
        const target = LEGS.test(name) ? q0.identity() : n.quaternion.clone();
        n.quaternion.slerpQuaternions(from, target, w);
      }
      if (w >= 1) this.settled = true;
      const hips = h.getNormalizedBoneNode("hips");
      if (hips) hips.position.lerpVectors(this.fromHips, this.restHips, w);
      return;
    }
    this.time += dt * this.rate * this.dir;
    if (c.loop) this.time = ((this.time % c.length) + c.length) % c.length;
    else if (this.time >= c.length || this.time <= 0) {
      this.time = Math.max(0, Math.min(c.length, this.time));
      this.done = true;
    }
    const f = this.time * c.fps;
    const i0 = Math.min(c.frames - 1, Math.floor(f));
    const i1 = c.loop ? (i0 + 1) % c.frames : Math.min(c.frames - 1, i0 + 1);
    const u = f - Math.floor(f);
    for (const [name, track] of Object.entries(c.bones)) {
      if (FINGER.test(name) && !this.fingers) continue;          // the library's hands are tight fists: hers stay relaxed
      if (this.upperOnly && LEGS.test(name)) {                   // her own legs: straight, under her
        const n = h.getNormalizedBoneNode(name as never);
        if (n) { const from = this.from.get(name); if (from && w < 1) n.quaternion.slerpQuaternions(from, q0.identity(), w); else n.quaternion.identity(); }
        continue;
      }
      const n = h.getNormalizedBoneNode(name as never);
      if (!n) continue;
      const a = track[i0], b = track[i1];
      q1.set(a[0], a[1], a[2], a[3]);
      q2.set(b[0], b[1], b[2], b[3]);
      q1.slerp(q2, u);
      const keep = this.release[name] ?? 0;
      if (keep > 0) q1.slerp(n.quaternion, keep);              // partly Behaviour's (looking at you)
      const from = this.from.get(name);
      if (from && w < 1) n.quaternion.slerpQuaternions(from, q1, w);
      else n.quaternion.copy(q1);
    }
    if (this.extraW > 0.001) {
      for (const [name, r] of Object.entries(this.extra)) {
        const n = h.getNormalizedBoneNode(name as never);
        if (!n || !r) continue;
        n.quaternion.multiply(q2.setFromEuler(new THREE.Euler(r[0] * this.extraW, r[1] * this.extraW, r[2] * this.extraW)));
      }
    }
    const hips = h.getNormalizedBoneNode("hips");
    if (hips && this.upperOnly) {
      if (w < 1) hips.position.lerpVectors(this.fromHips, this.restHips, w); else hips.position.copy(this.restHips);
    } else if (hips) {
      const a = c.hips[i0], b = c.hips[i1];
      const k = this.hipsHeight;
      const target = new THREE.Vector3(
        (a[0] + (b[0] - a[0]) * u) * k * this.flip,
        (a[1] + (b[1] - a[1]) * u) * k,
        (a[2] + (b[2] - a[2]) * u) * k * this.flip,
      );
      // the clip's hips are where they are in the world; the hips node sits under the model's root
      target.y += this.restHips.y - k;
      if (w < 1) hips.position.lerpVectors(this.fromHips, target, w);
      else hips.position.copy(target);
    }
  }

  /** Where the clip has the hips at a time (metres, in her body's frame: facing +Z), e.g. to sit her on the
   *  seat. The clips face -Z; a VRM 1.0 model faces +Z, and a VRM 0.x one is turned round to face +Z
   *  (VRMUtils.rotateVRM0), so either way the clip's x and z come out mirrored. */
  hipsAt(name: string, time: number): THREE.Vector3 | null {
    const c = this.clips.get(name);
    if (!c) return null;
    const i = Math.max(0, Math.min(c.frames - 1, Math.round(time * c.fps)));
    const p = c.hips[i];
    return new THREE.Vector3(-p[0] * this.hipsHeight, p[1] * this.hipsHeight, -p[2] * this.hipsHeight);
  }
}

const FINGER = /(Thumb|Index|Middle|Ring|Little)/;
const LEGS = /^(hips|(left|right)(UpperLeg|LowerLeg|Foot|Toes))$/;
/** standing clips whose legs we don't use */
const UPPER_ONLY = new Set(["idle", "idle_talk", "fold_arms", "phone", "yes", "no", "drink", "rail_call"]);
const q0 = new THREE.Quaternion();
/** clips whose curled fingers look right on her (folded arms: hands tucked away, not sticking out) */
const CLIP_FINGERS = new Set(["fold_arms"]);
const smooth = (x: number) => (x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x));
