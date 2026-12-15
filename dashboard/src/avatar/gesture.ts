/**
 * Gestures, drawn in code (no animation files): each is a pose as a function of time, which
 * behaviour.ts blends over his resting pose (easing in and out). Angles are radians on three-vrm's
 * normalised bones; for these VRoid (VRM 0.x) models +X is his right, -Z his front, +Y up, so
 *   right arm: z -1.2 = down by the side, 0 = straight out; y > 0 swings it forward
 *   left arm:  the mirror (z +1.2 down, y < 0 forward)
 *
 *   wave    right hand up by his face, waving (greetings)
 *   nod     two small nods (you said yes / approved)
 *   shake   head shake (you said no / declined)
 *   shrug   shoulders up, palms up in front (errors, "I'm not sure")
 *   chin    hand to chin, held while the big model thinks
 *   bounce  small happy hop (a task done)
 *   tilt    questioning head tilt, held while Sanae waits for a yes / no
 *   cheer   both fists up by the head, two little hops ([cheer] in her replies)
 *   cover_face  hands up over the face, head down, eyes shut (embarrassed, [cover_face])
 *   fan     fanning her face with her hand (a hot day, weather.ts)
 *   hug     arms wrapped round herself, a little shiver (a cold morning, weather.ts)
 *   stretch arms up over her head, leaning back, eyes shut (waking up, getting up off the sofa)
 *   read    held: a book in both hands in front of her, head down (pastimes.ts)
 *   draw    held: a sketchbook in her left hand, the right hand sketching in small strokes (pastimes.ts)
 */

import type { Channel } from "./face";

export type GestureName = "wave" | "nod" | "shake" | "shrug" | "chin" | "bounce" | "tilt" | "cheer" | "cover_face" | "fan" | "hug" | "stretch" | "read" | "draw";
export type Vec3 = [number, number, number];
export type Bones = Partial<Record<ArmBone, Vec3>>;

export const ARM_BONES = [
  "rightShoulder", "rightUpperArm", "rightLowerArm", "rightHand",
  "leftShoulder", "leftUpperArm", "leftLowerArm", "leftHand",
] as const;
export type ArmBone = (typeof ARM_BONES)[number];

/** Arms down from the T-pose the model is exported in. */
export const REST: Bones = {
  rightUpperArm: [0, 0, -1.2],
  rightLowerArm: [0, 0.25, -0.1],
  leftUpperArm: [0, 0, 1.2],
  leftLowerArm: [0, -0.25, 0.1],
};

export type GesturePose = {
  arms?: Bones;
  head?: Vec3;                                   // added pitch (+ = down), yaw, roll
  lean?: number;                                 // spine forward
  lift?: number;                                 // whole body up (metres)
  face?: Partial<Record<Channel, number>>;
};

type Def = { dur: number; hold?: boolean; easeIn: number; easeOut: number; pose: (t: number) => GesturePose };

const TAU = Math.PI * 2;

export const GESTURES: Record<GestureName, Def> = {
  wave: {
    dur: 2.4, easeIn: 0.35, easeOut: 0.45,
    pose: (t) => {
      // the wave comes from the wrist and forearm together, the wrist a beat behind (flow.ts adds the trail)
      const w = Math.sin(t * TAU * 2.0);
      const lag = Math.sin(t * TAU * 2.0 - 0.9);
      return {
        arms: {
          rightShoulder: [0, 0, 0.08],
          rightUpperArm: [0, 1.1 + 0.04 * w, -0.9],
          rightLowerArm: [0.1 * w, 0, 2.4 + 0.14 * w],
          rightHand: [0.15 * lag, 0, 0.38 * lag],
        },
        head: [0, 0.04, -0.06],
        face: { smile: 0.7, eyeSmile: 0.25, browSoft: 0.4 },
      };
    },
  },
  nod: {
    dur: 1.0, easeIn: 0.08, easeOut: 0.15,
    pose: (t) => ({ head: [0.13 * Math.max(0, Math.sin(t * TAU * 2.1)), 0, 0], face: { smile: 0.35, browSoft: 0.3 } }),
  },
  shake: {
    dur: 1.1, easeIn: 0.1, easeOut: 0.2,
    pose: (t) => ({ head: [0.02, 0.16 * Math.sin(t * TAU * 2.2) * (1 - t / 1.4), 0], face: { browDown: 0.25, mouthClose: 0.5 } }),
  },
  shrug: {
    dur: 1.7, easeIn: 0.3, easeOut: 0.45,
    pose: () => ({
      arms: {
        rightShoulder: [0, 0, 0.16],
        leftShoulder: [0, 0, -0.16],
        rightUpperArm: [0, 0.35, -1.2],              // elbows in, forearms forward, palms up
        leftUpperArm: [0, -0.35, 1.2],
        rightLowerArm: [0, 1.45, 0.15],
        leftLowerArm: [0, -1.45, -0.15],
        rightHand: [-1.0, 0, 0],
        leftHand: [-1.0, 0, 0],
      },
      head: [-0.02, 0, 0.12],
      face: { browSad: 0.55, browUp: 0.2, frown: 0.25, mouthClose: 0.5 },
    }),
  },
  chin: {
    dur: 0, hold: true, easeIn: 0.5, easeOut: 0.5,
    pose: () => ({
      arms: {
        rightUpperArm: [0, 1.0, -1.3],
        rightLowerArm: [0, 2.12, 0.3],
        rightHand: [0, 0.9, 0],
      },
      head: [0.04, 0.05, -0.08],
      face: { browDown: 0.35, eyeFocus: 0.2, frown: 0.2, mouthClose: 0.7 },
    }),
  },
  bounce: {
    dur: 0.9, easeIn: 0.05, easeOut: 0.2,
    pose: (t) => {
      const hop = Math.max(0, Math.sin(t * TAU * 1.6));
      return { lift: hop * 0.018, head: [-0.03 * hop, 0, 0], face: { smile: 0.9, eyeSmile: 0.35, browSoft: 0.5 } };
    },
  },
  tilt: {
    dur: 0, hold: true, easeIn: 0.35, easeOut: 0.35,
    pose: () => ({ head: [-0.02, 0.04, 0.14], lean: 0.03, face: { browUp: 0.45, eyeWide: 0.12, mouthClose: 0.5 } }),
  },
  cheer: {
    dur: 1.7, easeIn: 0.22, easeOut: 0.35,
    pose: (t) => {
      const hop = Math.max(0, Math.sin(Math.max(0, t - 0.15) * TAU * 1.5)) * (t < 1.35 ? 1 : 0);
      const pump = Math.sin(t * TAU * 1.5) * 0.12;
      return {
        arms: {
          rightUpperArm: [0, 0.55, -0.55 + pump],
          rightLowerArm: [0, 0.2, 2.1],
          rightHand: [0, 0, 0.3],
          leftUpperArm: [0, -0.55, 0.55 - pump],
          leftLowerArm: [0, -0.2, -2.1],
          leftHand: [0, 0, -0.3],
        },
        lift: hop * 0.02,
        head: [-0.05, 0, 0.04],
        face: { smile: 0.9, eyeSmile: 0.5, browUp: 0.35, browSoft: 0.4 },
      };
    },
  },
  cover_face: {
    dur: 2.6, easeIn: 0.35, easeOut: 0.5,
    pose: (t) => ({
      arms: {
        rightUpperArm: [0, 1.2, -0.72],
        rightLowerArm: [0, 2.5, 0.62],
        rightHand: [0, 0.45, 0.3],
        leftUpperArm: [0, -1.2, 0.72],
        leftLowerArm: [0, -2.5, -0.62],
        leftHand: [0, -0.45, -0.3],
      },
      head: [0.2, 0.06 * Math.sin(t * TAU * 1.2), 0.04],
      lean: 0.05,
      face: { eyeSmile: 1, browSad: 0.5, smile: 0.3 },
    }),
  },
  fan: {
    dur: 3.4, easeIn: 0.4, easeOut: 0.5,
    pose: (t) => {
      // the hand flaps from the wrist in front of her face, quick and a bit tired
      const f = Math.sin(t * TAU * 3.2);
      return {
        arms: {
          rightUpperArm: [0, 0.75, -0.72],
          rightLowerArm: [0, 2.3, 0.45 + 0.05 * f],
          rightHand: [0, 0.15, 0.55 * f],
        },
        head: [-0.08, -0.04, 0.05],
        face: { browSad: 0.45, eyeFocus: 0.15, mouthClose: 0.2 },
      };
    },
  },
  hug: {
    dur: 4.2, easeIn: 0.5, easeOut: 0.6,
    pose: (t) => {
      // arms crossed high, hands on her upper arms, shoulders up and a small shiver
      const s = Math.sin(t * TAU * 7) * 0.022 * Math.max(0, 1 - Math.abs(t - 2) / 2);
      return {
        arms: {
          rightShoulder: [0, 0, 0.1 + s],
          leftShoulder: [0, 0, -0.1 - s],
          rightUpperArm: [0, 1.35, -1.2],
          rightLowerArm: [0, 2.4, -0.02],
          rightHand: [0, 0.3, 0],
          leftUpperArm: [0, -1.3, 1.2],
          leftLowerArm: [0, -2.35, 0.02],
          leftHand: [0, -0.3, 0],
        },
        head: [0.08, 0, 0],
        lean: 0.03,
        face: { browSad: 0.5, mouthClose: 0.8, eyeFocus: 0.1 },
      };
    },
  },
  stretch: {
    dur: 3.8, easeIn: 0.7, easeOut: 0.9,
    pose: (t) => {
      const sway = Math.sin(t * TAU * 0.35) * 0.05;
      return {
        arms: {
          rightUpperArm: [0, 0.25, 1.25 + sway],
          rightLowerArm: [0, 0.35, 0.45],
          rightHand: [0, 0, 0.3],
          leftUpperArm: [0, -0.25, -1.25 + sway],
          leftLowerArm: [0, -0.35, -0.45],
          leftHand: [0, 0, -0.3],
        },
        head: [-0.16, 0, sway],
        lean: -0.07,
        face: { eyeSmile: 0.95, browSoft: 0.5, browSad: 0.2 },
      };
    },
  },
  read: {
    dur: 0, hold: true, easeIn: 0.8, easeOut: 0.7,
    pose: (t) => ({
      arms: {
        rightUpperArm: [0, 0.55, -1.15],
        rightLowerArm: [0, 1.95, 0.35],
        rightHand: [0, 0, -0.3],
        leftUpperArm: [0, -0.55, 1.15],
        leftLowerArm: [0, -1.95, -0.35],
        leftHand: [0, 0, 0.3],
      },
      head: [0.32, 0.03 * Math.sin(t * 0.4), 0],      // eyes on the page, drifting along the lines
      face: { mouthClose: 0.6, browSoft: 0.2 },
    }),
  },
  draw: {
    dur: 0, hold: true, easeIn: 0.8, easeOut: 0.7,
    pose: (t) => {
      // short strokes with pauses, like sketching
      const on = Math.sin(t * 0.9) > -0.3 ? 1 : 0.2;
      const a = t * TAU * 2.4;
      return {
        arms: {
          leftUpperArm: [0, -0.45, 1.15],
          leftLowerArm: [0, -1.6, -0.3],
          leftHand: [0, 0, 0.25],
          rightUpperArm: [0, 0.8, -1.08],
          rightLowerArm: [0, 1.85 + 0.06 * Math.sin(a) * on, -0.05],
          rightHand: [0.12 * Math.sin(a) * on, 0, 0.1 * Math.cos(a * 0.5) * on],
        },
        head: [0.36, -0.05, 0.04],
        face: { mouthClose: 0.7, eyeFocus: 0.15 },
      };
    },
  },
};

/** Gestures that use the arms (they play one after another); the rest are quick head moves. */
export const ARM_GESTURES = new Set<GestureName>(["wave", "shrug", "cheer", "cover_face", "fan", "hug", "stretch"]);

/**
 * Talking hands: while he speaks a longer sentence he may bring one or both forearms up in front
 * (hands at chest height, inside the picture) and move them in small beats on stressed words.
 * Blended by behaviour.ts under any gesture; flow.ts adds the beats, the slow drift and the follow-through.
 */
export type TalkName = "right" | "both" | "left";

export const TALK: Record<TalkName, Bones> = {
  right: {                                       // one hand up, fingers up, palm in: making a point
    rightUpperArm: [0, 0.5, -1.2],
    rightLowerArm: [0, 1.7, 0.55],
    rightHand: [0, 0, -0.2],
  },
  left: {
    leftUpperArm: [0, -0.5, 1.2],
    leftLowerArm: [0, -1.7, -0.55],
    leftHand: [0, 0, 0.2],
  },
  both: {                                        // both hands in front of the chest, explaining
    rightUpperArm: [0, 0.7, -1.1],
    rightLowerArm: [0, 1.5, 0.45],
    rightHand: [0, 0, -0.2],
    leftUpperArm: [0, -0.7, 1.1],
    leftLowerArm: [0, -1.5, -0.45],
    leftHand: [0, 0, 0.2],
  },
};
