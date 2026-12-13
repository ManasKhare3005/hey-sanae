/**
 * Flowing arms. Real arms don't snap to a pose as one rigid piece: the shoulder and upper arm lead,
 * the forearm follows a moment later and the hand trails behind, overshooting a touch before it
 * settles. So every arm bone follows its target pose through its own soft spring (lower bones softer
 * and a little bouncier), which turns any pose change (a gesture, the talking hands, a beat) into an
 * arc with follow-through instead of a straight hinge.
 *
 * While she explains, her hands also drift in slow loops and her palms turn and open (drift()), and a
 * beat on a stressed word is a small forward-and-out stroke with a wrist flick (BEAT), not an up-down tap.
 * Fingers rest in a relaxed curl (fingers()), opening a little while she talks.
 */
import type { VRM } from "@pixiv/three-vrm";
import type { ArmBone, Bones, Vec3 } from "./gesture";

// natural frequency (rad/s) and damping per bone: < 1 = a little overshoot
const SPRING: Record<string, [number, number]> = {
  Shoulder: [16, 1.0],
  UpperArm: [12, 0.9],
  LowerArm: [10, 0.78],
  Hand: [8.5, 0.62],
};

const kind = (b: string) => b.replace(/^(left|right)/, "");

export class ArmFlow {
  private x: Partial<Record<ArmBone, Vec3>> = {};
  private v: Partial<Record<ArmBone, Vec3>> = {};

  /** Follow the target pose; returns the pose to show. */
  step(b: ArmBone, target: Vec3, dt: number): Vec3 {
    const x = this.x[b], v = this.v[b];
    if (!x || !v || dt <= 0 || dt > 0.5) {        // first frame or a long pause: jump there
      this.x[b] = [...target] as Vec3;
      this.v[b] = [0, 0, 0];
      return target;
    }
    const [w, z] = SPRING[kind(b)] ?? [12, 0.9];
    const n = Math.max(1, Math.ceil(dt / 0.008));  // small steps: stable at any frame rate
    const h = dt / n;
    for (let s = 0; s < n; s++) {
      for (let i = 0; i < 3; i++) {
        const a = w * w * (target[i] - x[i]) - 2 * z * w * v[i];
        v[i] += a * h;
        x[i] += v[i] * h;
      }
    }
    return [x[0], x[1], x[2]];
  }
}

const mirror = (p: Vec3): Vec3 => [p[0], -p[1], -p[2]];

/** Slow loops of the talking hands (added to the talking pose, times its weight). Right side; left mirrored
 * with its own timing so the hands never move as twins. */
export function drift(t: number, wander: (t: number, seed: number) => number, question: boolean): Bones {
  const side = (s: number): Partial<Record<string, Vec3>> => ({
    UpperArm: [0, 0.1 * wander(t * 1.6, s), 0.06 * wander(t * 1.4, s + 1)],
    LowerArm: [0, 0.16 * wander(t * 1.8, s + 2), 0.09 * wander(t * 1.5, s + 3)],
    // palms turn (roll) and tip; on a question they open upward
    Hand: [0.3 * wander(t * 1.3, s + 4) - (question ? 0.55 : 0), 0.12 * wander(t * 1.7, s + 5), 0.12 * wander(t * 2.1, s + 6)],
  });
  const r = side(11), l = side(23);
  const out: Bones = {};
  for (const k of ["UpperArm", "LowerArm", "Hand"]) {
    out[`right${k}` as ArmBone] = r[k];
    out[`left${k}` as ArmBone] = mirror(l[k]!);
  }
  return out;
}

/** A beat: forward and out from the shoulder, forearm lifts, the wrist flicks (right; left mirrored). */
const BEAT_R: Partial<Record<string, Vec3>> = {
  UpperArm: [0, 0.07, 0.03],
  LowerArm: [0, 0.1, -0.1],
  Hand: [0.14, 0, -0.16],
};
export const BEAT: Bones = {
  rightUpperArm: BEAT_R.UpperArm, rightLowerArm: BEAT_R.LowerArm, rightHand: BEAT_R.Hand,
  leftUpperArm: mirror(BEAT_R.UpperArm!), leftLowerArm: mirror(BEAT_R.LowerArm!), leftHand: mirror(BEAT_R.Hand!),
};

const FINGERS = ["Index", "Middle", "Ring", "Little"] as const;
const JOINTS = ["Proximal", "Intermediate", "Distal"] as const;
// curl per joint (rad), more toward the little finger, like a hand at rest
const CURL = { Index: 0.16, Middle: 0.22, Ring: 0.28, Little: 0.34 };

/** Relaxed fingers; open 0..1 straightens them (talking), fist 0..1 closes them (cheer). */
export function fingers(vrm: VRM, t: number, open: number, fist = 0) {
  const h = vrm.humanoid;
  for (const [side, sign] of [["right", -1], ["left", 1]] as const) {
    FINGERS.forEach((f, fi) => {
      const base = CURL[f] * (1 - 0.55 * open) + 0.05 * Math.sin(t * 0.4 + fi + (sign > 0 ? 2 : 0));
      JOINTS.forEach((j, ji) => {
        const c = base * (ji === 0 ? 0.8 : ji === 1 ? 1.25 : 0.9) + fist * (ji === 0 ? 1.35 : 1.5);
        h.getNormalizedBoneNode(`${side}${f}${j}` as never)?.rotation.set(0, 0, sign * c);
      });
    });
    // thumb tucks a little toward the palm
    h.getNormalizedBoneNode(`${side}ThumbProximal` as never)?.rotation.set(0, sign * -0.2 * (1 - 0.4 * open) + sign * -0.4 * fist, 0);
    h.getNormalizedBoneNode(`${side}ThumbIntermediate` as never)?.rotation.set(0, 0, sign * 0.15 * (1 + fist));
  }
}
