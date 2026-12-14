/**
 * Hanging out with her on her own screen: little things that need no words from you.
 *   tap her head          a head pat: eyes shut, a smile, "ehehe~" (silent, in her bubble); lots of pats: shy
 *   tap her anywhere else talk to her, as before (she listens)
 *   poke her a lot        (4 taps on her within 5 s) "hey!", a pout
 *   tap her asleep        she stirs ("mmh... five more minutes"); tap again within 10 s to wake her and talk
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
const STIR = ["mmh… five more minutes…", "zz… huh?…", "mm…"];
const SLEEP_PAT = ["mm… ♪", "…ehehe…"];
const pick = (a: string[]) => a[Math.floor(Math.random() * a.length)];

type Deps = {
  vrm: VRM; camera: THREE.Camera; behaviour: Behaviour; bubble: Bubble | null;
  sleeping: () => boolean;
  listen: () => void;
  /** look at a point on the screen (window-height units from her head, as the mouse) or stop (null) */
  glance: (x: number | null, y?: number) => void;
  share: () => Promise<boolean>;
};

export class Hangout {
  private pats: number[] = [];
  private pokes: number[] = [];
  private stirredAt = -1e9;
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
    if (where === "head") {
      this.pats = [...this.pats.filter((t) => now - t < 8000), now];
      if (this.d.sleeping()) { this.say(pick(SLEEP_PAT)); this.last = "sleep_pat"; return; }
      const shy = this.pats.length >= 4;
      b.setEmotion(shy ? "shy" : "laugh", 2600);
      if (!shy) b.gesture("nod");
      this.say(pick(shy ? SHY : PAT));
      this.last = shy ? "shy" : "pat";
      return;
    }
    if (where === "body") {
      if (this.d.sleeping() && now - this.stirredAt > 10_000) {
        this.stirredAt = now;
        b.setEmotion("sleepy", 3000);
        this.say(pick(STIR), 2600);
        this.last = "stir";
        return;
      }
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
