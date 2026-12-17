/**
 * Hanging out with her on her own screen: little things that need no words from you.
 *   tap her head          a head pat: eyes shut, a smile, "ehehe~" (silent, in her bubble); lots of pats: shy
 *   tap her anywhere else talk to her, as before (she listens)
 *   poke her a lot        (4 taps on her within 5 s) "hey!", a pout
 *   tap her asleep        taps 1-3 (within 20 s of each other): sleepy mumbles ("mmh... five more minutes"),
 *                         she stays asleep; the 4th wakes her for real (she sits up, stretches, stays up)
 *   tap the room          she glances over at where you tapped
 *   the thought button    "what's on your mind?": she tells you out loud (Sanae: /api/avatar/share), then
 *                         listens for your answer without the wake word
 * Tap lines are silent (her bubble only), so none of this needs the voice or the chat model.
 */
import * as THREE from "three";
import type { VRM } from "@pixiv/three-vrm";
import type { Behaviour } from "./behaviour";
import type { Bubble } from "../live2d/bubble";

const PAT = ["ehehe~", "hehe", "mm~ ♪", "ehehe, hi", "♪"];
const SHY = ["o-okay, that's enough…", "you're messing up my hair!", "hey… that's embarrassing"];
const POKE = ["hey! what was that for~", "hey!", "mou… stop poking"];
// sleepy lines by tap: the first barely stirs, the third is begging; the 4th tap wakes her (WOKEN)
const STIR = [
  ["mm…", "zz… huh?…", "mm… ♪", "…ehehe…"],
  ["mmh… five more minutes…", "five more minutes…", "nnh… 's still dark…"],
  ["just… five more minutes… please…", "mmh… lemme sleep…", "nooo… five more…"],
];
const WOKEN = ["…okay, okay, I'm up…", "hnn… fine, I'm awake… hi", "*yawn*… you win… hi"];
const pick = (a: string[]) => a[Math.floor(Math.random() * a.length)];

type Deps = {
  vrm: VRM; camera: THREE.Camera; behaviour: Behaviour; bubble: Bubble | null;
  sleeping: () => boolean;
  /** wake her for real (the 4th tap while she sleeps) */
  wake: () => void;
  /** a tap while she's up: keeps her up a while at night */
  touched: () => void;
  listen: () => void;
  /** look at a point on the screen (window-height units from her head, as the mouse) or stop (null) */
  glance: (x: number | null, y?: number) => void;
  share: () => Promise<boolean>;
};

export class Hangout {
  private pats: number[] = [];
  private pokes: number[] = [];
  private sleepTaps: number[] = [];
  private glanceTimer = 0;
  readonly button: HTMLButtonElement;
  /** for checks: what the last tap did */
  last = "";

  constructor(private d: Deps) {
    this.button = document.createElement("button");
    this.button.id = "mind-btn";
    this.button.title = "What's on your mind?";
    this.button.innerHTML = THOUGHT;
    this.button.addEventListener("click", () => this.askMind());
    document.body.appendChild(this.button);
  }

  /** A single tap at window pixels (x, y). */
  tap(x: number, y: number) {
    const where = this.where(x, y);
    const now = performance.now();
    const b = this.d.behaviour;
    if (where && this.d.sleeping()) {                      // head or body: sleepy until the 4th tap
      this.sleepTaps = [...this.sleepTaps.filter((t) => now - t < 20_000), now];
      const n = this.sleepTaps.length;
      if (n >= 4) {
        this.sleepTaps = [];
        this.d.wake();
        b.setEmotion("sleepy", 6000);
        this.say(pick(WOKEN), 3200);
        this.last = "wake";
        return;
      }
      b.setEmotion("sleepy", 3000);
      this.say(pick(STIR[n - 1]), 2600);
      this.last = `stir${n}`;
      return;
    }
    if (where) this.d.touched();
    if (where === "head") {
      this.pats = [...this.pats.filter((t) => now - t < 8000), now];
      const shy = this.pats.length >= 4;
      b.setEmotion(shy ? "shy" : "laugh", 2600);
      if (!shy) b.gesture("nod");
      this.say(pick(shy ? SHY : PAT));
      this.last = shy ? "shy" : "pat";
      return;
    }
    if (where === "body") {
      this.pokes = [...this.pokes.filter((t) => now - t < 5000), now];
      if (this.pokes.length >= 4) {
        this.pokes = [];
        b.setEmotion("surprised", 1800);
        b.gesture("shake");
        this.say(pick(POKE));
        this.last = "poke";
        return;
      }
      this.last = "talk";
      this.d.listen();
      return;
    }
    // the room: a glance over there
    const head = this.screen(this.headPoint());
    const h = window.innerHeight;
    this.d.glance((x - head.x) / h, (y - head.y) / h);
    clearTimeout(this.glanceTimer);
    this.glanceTimer = window.setTimeout(() => this.d.glance(null), 1600);
    this.last = "glance";
  }

  private async askMind() {
    this.button.classList.add("on");
    const ok = await this.d.share().catch(() => false);
    if (ok) {
      this.d.behaviour.setEmotion("thinking", 2500);
    } else {
      this.say("hm? give me a sec…", 1800);          // she's busy (talking, thinking) or the models sleep
    }
    setTimeout(() => this.button.classList.remove("on"), 1200);
  }

  private say(text: string, ms = 2200) {
    this.d.bubble?.whisper(text, ms);
  }

  // ----- where a tap landed on her (her bones on the screen; no ray casting through the skinned mesh) -----
  private bone(name: string): THREE.Vector3 | null {
    const h = this.d.vrm.humanoid;
    const n = h.getRawBoneNode(name as never) ?? h.getNormalizedBoneNode(name as never);
    return n ? n.getWorldPosition(new THREE.Vector3()) : null;
  }

  private headPoint(): THREE.Vector3 {
    return (this.bone("head") ?? new THREE.Vector3(0, 1.4, 0)).add(new THREE.Vector3(0, 0.09, 0));
  }

  private screen(p: THREE.Vector3): THREE.Vector2 {
    const v = p.clone().project(this.d.camera);
    return new THREE.Vector2((v.x + 1) / 2 * window.innerWidth, (1 - v.y) / 2 * window.innerHeight);
  }

  /** Pixels per metre at a point (for how thick her body is on the screen). */
  private scale(p: THREE.Vector3): number {
    const right = new THREE.Vector3(1, 0, 0).applyQuaternion(this.d.camera.quaternion).multiplyScalar(0.1);
    return this.screen(p).distanceTo(this.screen(p.clone().add(right))) * 10;
  }

  where(x: number, y: number): "head" | "body" | null {
    const tap = new THREE.Vector2(x, y);
    const head = this.headPoint();
    const ppm = this.scale(head);
    if (this.screen(head).distanceTo(tap) < 0.17 * ppm) return "head";       // finger-sized on the 7" screen
    const SEGMENTS: [string, string, number][] = [
      ["neck", "hips", 0.15], ["hips", "leftLowerLeg", 0.09], ["hips", "rightLowerLeg", 0.09],
      ["leftLowerLeg", "leftFoot", 0.07], ["rightLowerLeg", "rightFoot", 0.07],
      ["leftUpperArm", "leftLowerArm", 0.06], ["leftLowerArm", "leftHand", 0.06],
      ["rightUpperArm", "rightLowerArm", 0.06], ["rightLowerArm", "rightHand", 0.06],
    ];
    for (const [a, b, r] of SEGMENTS) {
      const pa = this.bone(a), pb = this.bone(b);
      if (!pa || !pb) continue;
      const sa = this.screen(pa), sb = this.screen(pb);
      const ab = sb.clone().sub(sa);
      const t = Math.max(0, Math.min(1, tap.clone().sub(sa).dot(ab) / Math.max(1e-6, ab.lengthSq())));
      if (sa.clone().addScaledVector(ab, t).distanceTo(tap) < r * ppm) return "body";
    }
    return null;
  }
}

const THOUGHT = `<svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="currentColor" stroke-width="1.7"
  stroke-linecap="round" stroke-linejoin="round"><path d="M7.5 15.5a4.5 4.5 0 0 1-.6-8.96A5 5 0 0 1 16.6 5.6a4 4 0 0 1 .9 7.9 3.5 3.5 0 0 1-3.4 2H7.5z"/>
  <circle cx="7" cy="19" r="1.3"/><circle cx="4.2" cy="21.4" r="0.8"/></svg>`;
