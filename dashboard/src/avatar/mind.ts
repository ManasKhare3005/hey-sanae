/**
 * Her own life in her room (her own screen): what she feels like doing, decided by a few needs and the
 * time, the weather and whether you're talking. No language model, no GPU: simple scores, a dice roll
 * weighted by them, and how long each thing lasts. Everything she does is silent.
 *
 * Needs (0..1): energy (low late at night), boredom (grows while she stays put), curiosity (grows over
 * time; the window wins at sunrise/sunset and in rain), coziness (cold, rain, evenings: the sofa),
 * company (grows after you've talked; she stays near the front for a while).
 *
 * Night: from 23:30 she lies down on the sofa and sleeps (a blanket when it's cold, rainy or winter)
 * until 7:00; then she wakes, sits up, folds the blanket, gets up, looks out of the window, and puts on
 * the day's outfit (walking out of view to change). Taps while she sleeps only get sleepy mumbles
 * (hangout.ts); the 4th tap wakes her for real: she sits up, stretches and stays up while you're around,
 * then goes back to bed after STAY_UP_S with nothing from you.
 *
 * On the sofa she often reads or sketches (pastimes.ts); she stretches after waking up, when she gets up
 * after a long sit, and now and then in a quiet moment.
 *
 * You talk to her (step 5 of the plan): she reacts at once (a turn of the head) and then
 *   - at the window: turns to you and talks from there;
 *   - on the sofa: stays sitting (sits up if she was lying) and talks from there;
 *   - anywhere else: walks over to you first; her voice waits until she's there (api.hold).
 * A while after the conversation she goes back to her own things (or back to sleep at night).
 */
import * as THREE from "three";
import type { Behaviour } from "./behaviour";
import type { Blanket } from "./blanket";
import type { Motion } from "./motion";
import type { Pastimes } from "./pastimes";
import type { Place, Roamer } from "./roam";

export type Weather = { now?: number; high?: number; code?: number; rain?: number; wind?: number; unit?: string } | null;
export type MindDeps = {
  roamer: Roamer; motion: Motion; behaviour: Behaviour; blanket: Blanket;
  camera: THREE.Camera;
  now: () => Date;
  sunElevation: (d: Date) => number;
  weather: () => Weather;
  /** her voice waits while she walks over (seconds; 0 = go) */
  hold: (seconds: number) => void;
  /** today's outfit (or "" = keep), and putting it on */
  dailyOutfit: () => Promise<string>;
  wearing: () => string;
  dress: (name: string) => void;
  /** reading / sketching on the sofa, stretching (pastimes.ts) */
  pastimes?: Pastimes;
};

type Act = {
  name: string;
  score: () => number;
  start: () => void;
  secs: [number, number];
};

const RAINY = (c?: number) => c !== undefined && ((c >= 51 && c <= 67) || (c >= 80 && c <= 82) || c >= 95);
const SNOWY = (c?: number) => c !== undefined && ((c >= 71 && c <= 77) || c === 85 || c === 86);
const rand = (a: number, b: number) => a + Math.random() * (b - a);
const clamp = (v: number) => Math.max(0, Math.min(1, v));

const BED_AT = 23.5;                                      // she goes to bed at 11:30 PM
const WAKE_AT = 7;                                        // and sleeps until 7:00 AM
const STAY_UP_S = 20 * 60;                                // tapped awake at night: back to bed after 20 quiet min

export class Mind {
  energy = 1;
  boredom = 0.2;
  curiosity = 0.4;
  coziness = 0.3;
  company = 0;
  act: string | null = null;
  private until = 0;                                       // seconds (performance clock) the act ends
  private pauseUntil = 0;                                  // an idle moment between things
  private t = 0;
  private acts: Act[];
  private recent: string[] = [];
  /** asleep for the night (or a nap while the laptop's models sleep) */
  sleeping = false;
  private napping = false;
  private wakeAt = 0;                                      // hours (e.g. 8.2) she wakes today
  private wakeDay = "";
  private talking = false;
  private talkEndedAt = -999;
  private dressedDay = "";
  private moving = false;                                  // walking over to you to talk
  private satAt = -1;                                      // when she sat down on the sofa (t)
  private upUntil = -1;                                    // woken at night by your taps: up until this (t)

  constructor(private d: MindDeps) {
    const r = d.roamer;
    this.acts = [
      { name: "window", secs: [40, 130], score: () => 0.6 + this.curiosity * 0.8 + this.windowPull(),
        start: () => r.leanAtWindow() },
      { name: "sofa", secs: [70, 240], score: () => 0.4 + this.coziness * 0.9 + (1 - this.energy) * 0.8,
        start: () => { this.satAt = this.t; r.sit(() => this.pastime()); } },
      { name: "shelf", secs: [18, 40], score: () => 0.35 + this.boredom * 0.7 + this.curiosity * 0.3,
        start: () => r.goTo("shelf", () => this.once("interact", 0.5)) },
      { name: "plant", secs: [12, 22], score: () => 0.2 + this.boredom * 0.4,
        start: () => r.goTo("plant", () => this.once("kneel", 0.3)) },
      { name: "middle", secs: [20, 60], score: () => 0.35 + this.boredom * 0.3,
        start: () => r.goTo("middle", () => d.motion.play("fold_arms", { fade: 0.6 })) },
      { name: "front", secs: [30, 110], score: () => 0.3 + this.company * 1.4,
        start: () => r.goTo("front", () => r.standFree()) },
    ];
  }

  /** The window is more interesting at sunrise / sunset, in rain or snow, and first thing in the morning. */
  private windowPull(): number {
    const now = this.d.now();
    const e = this.d.sunElevation(now);
    const w = this.d.weather();
    let p = 0;
    if (e > -4 && e < 8) p += 0.9;                         // golden hour
    if (RAINY(w?.code) || SNOWY(w?.code)) p += 0.7;
    if (now.getHours() >= 7 && now.getHours() < 10) p += 0.3;
    return p;
  }

  /** Sat down on the sofa: often a book or her sketchbook (not late at night: she's winding down). */
  private pastime() {
    const p = this.d.pastimes;
    if (!p || this.act !== "sofa") return;
    const roll = Math.random(), late = this.hours() >= 22.5;
    if (roll < (late ? 0.5 : 0.4)) p.start("read");
    else if (!late && roll < 0.7) p.start("draw");
  }

  private once(clip: string, fade: number) {
    const m = this.d.motion;
    m.load(clip).then(() => m.play(clip, { fade }));
  }

  private cold(): boolean {
    const w = this.d.weather();
    const month = this.d.now().getMonth();
    const t = w?.now ?? w?.high;
    const f = t === undefined ? undefined : w?.unit === "celsius" ? t * 9 / 5 + 32 : t;
    return (f !== undefined && f < 62) || RAINY(w?.code) || SNOWY(w?.code) || month === 11 || month <= 1;
  }

  private hours(): number { const n = this.d.now(); return n.getHours() + n.getMinutes() / 60; }
  private day(): string { const n = new Date(this.d.now().getTime() - 4 * 3600e3); return n.toDateString(); }

  /** Bedtime: from 23:30 every night (laptop awake or not) until her wake time in the morning. */
  private bedtime(): boolean {
    const day = this.day();
    if (day !== this.wakeDay) { this.wakeDay = day; this.wakeAt = WAKE_AT; }
    if (this.t < this.upUntil) return false;               // you woke her: she stays up a while
    const h = this.hours();
    return h >= BED_AT || h < this.wakeAt;
  }

  /** You tapped her awake at night (hangout.ts, the 4th tap): up for real, until you leave her be. */
  wakeForYou() {
    this.upUntil = this.t + STAY_UP_S;
    if (this.sleeping && !this.napping) this.wakeUp(false);
  }

  /** Anything from you while she's up at night keeps her up a while longer. */
  keepUp() {
    if (this.t < this.upUntil) this.upUntil = this.t + STAY_UP_S;
  }

  // ----- talking -----

  /** Every frame: is she being talked to (listening / thinking / speaking, or a conversation window)? */
  setTalking(on: boolean) {
    if (on === this.talking) return;
    this.talking = on;
    if (on) this.startTalk();
    else {
      this.talkEndedAt = this.t;
      this.keepUp();
      this.d.hold(0);
      this.moving = false;
      this.d.motion.release = {};
      if (this.d.roamer.state === "sit") this.d.motion.play("sit_idle", { fade: 0.8 });
    }
  }

  private yawToYou(): number {
    const c = this.d.camera.position, p = this.d.roamer.pos;
    return Math.atan2(c.x - p.x, c.z - p.z);
  }

  private startTalk() {
    const { roamer: r, motion: m, behaviour: b } = this.d;
    this.company = 1;
    this.act = "talk";
    b.gazeAt = null;                                       // eyes on you
    b.dozing = 0;
    this.d.pastimes?.stop();                               // the book goes down
    if (this.sleeping) { this.sleeping = false; this.napping = false; this.d.blanket.target = 0; }
    if (r.state === "lie" || r.state === "lying_down") {
      r.sitUp(() => { m.play("sit_talk", { fade: 0.5 }); m.release = TALK_HEAD; });
    } else if (r.state === "sit" || r.state === "sitting_down") {
      m.play("sit_talk", { fade: 0.5 });
      m.release = TALK_HEAD;
    } else if (r.place === "window" || r.state === "lean") {
      r.getUp(() => r.turnTo(this.yawToYou(), () => r.standFree()));   // turns round and talks from the window
    } else if (r.place === "front" && !r.busy) {
      r.turnTo(this.yawToYou(), () => r.standFree());
    } else {
      // walking about: she comes over first; the answer waits for her
      this.moving = true;
      this.d.hold(8);
      r.goTo("front", () => { this.moving = false; this.d.hold(0); r.turnTo(this.yawToYou(), () => r.standFree()); });
    }
  }

  // ----- the day -----

  private pick() {
    const now = performance.now() / 1000;
    const scored = this.acts.map((a) => ({ a, s: Math.max(0.01, a.score()) * (this.recent.includes(a.name) ? 0.3 : 1) }));
    const total = scored.reduce((s, x) => s + x.s, 0);
    let roll = Math.random() * total;
    const choice = scored.find((x) => (roll -= x.s) <= 0)?.a ?? scored[0].a;
    this.act = choice.name;
    this.recent = [choice.name, ...this.recent].slice(0, 2);
    this.until = now + rand(choice.secs[0], choice.secs[1]) * (this.hours() >= 21 || this.hours() < 2 ? 1.4 : 1);
    this.d.motion.release = {};
    const p = this.d.pastimes;
    const longSit = this.d.roamer.state === "sit" && this.satAt >= 0 && this.t - this.satAt > 90 && choice.name !== "sofa";
    p?.stop();
    if (longSit && p && Math.random() < 0.6) {             // a stretch before she gets up
      p.stretch();
      setTimeout(() => { if (this.act === choice.name) choice.start(); }, 4200);
    } else choice.start();
    if (choice.name !== "sofa") this.satAt = -1;
    if (choice.name === "sofa") this.boredom *= 0.5;
    if (choice.name === "window") this.curiosity *= 0.4;
    this.boredom *= 0.6;
  }

  private goToSleep(nap: boolean) {
    const { roamer: r, blanket, behaviour: b } = this.d;
    this.sleeping = true;
    this.napping = nap;
    this.act = nap ? "nap" : "sleep";
    b.gazeAt = null;
    this.d.pastimes?.stop();
    r.lieDown(() => {
      if (!nap || this.cold()) {
        blanket.drape(r.vrmRef, r.meta.sofa.seat_y, r.meta.sofa.x0 + 0.12);
        blanket.target = this.cold() ? 1 : 0;
      }
    });
  }

  private wakeUp(morning = true) {
    const { roamer: r, blanket, behaviour: b, motion: m } = this.d;
    this.sleeping = false;
    this.napping = false;
    b.dozing = 0;
    blanket.target = 0;                                    // folds it away as she sits up
    this.act = "waking";
    r.sitUp(() => {
      m.play("sit_idle", { fade: 0.4 });
      setTimeout(() => this.d.pastimes?.stretch(), 900);     // a big morning stretch
      const up = () => { this.act = null; this.until = 0; };
      setTimeout(() => (morning ? this.dressForTheDay(up) : up()), 5500);   // no changing clothes at 2 AM
    });
  }

  /** Her outfit for today: if it's not what she has on, she walks out of view, changes, comes back. */
  private async dressForTheDay(then: () => void) {
    const day = this.day();
    if (this.dressedDay === day) { then(); return; }
    this.dressedDay = day;
    this.act = "changing";
    let pick = "";
    try { pick = await this.d.dailyOutfit(); } catch { /* keep */ }
    if (!pick || pick === this.d.wearing()) { then(); return; }
    this.d.roamer.goTo("away", () => {
      setTimeout(() => {
        this.d.dress(pick);
        this.d.roamer.goTo("front", () => { this.d.roamer.standFree(); then(); });
      }, 3500);
    });
  }

  update(dt: number, modelsAsleep: boolean) {
    this.t += dt;
    const { roamer: r, behaviour: b } = this.d;
    // needs drift
    const h = this.hours();
    this.energy = clamp(0.55 + 0.45 * Math.cos(((h - 15) / 24) * Math.PI * 2));   // lowest ~3 AM
    this.boredom = clamp(this.boredom + dt / 600);
    this.curiosity = clamp(this.curiosity + dt / 900);
    this.coziness = clamp((this.cold() ? 0.5 : 0.2) + (h >= 19 || h < 6 ? 0.3 : 0));
    this.company = clamp(this.company - dt / 900);
    // eyes: shut while asleep, out of the window, where she's going; on you otherwise
    b.dozing += ((this.sleeping && r.state === "lie" ? 1 : 0) - b.dozing) * Math.min(1, dt * 1.5);
    this.d.blanket.update(dt);
    this.d.pastimes?.update(dt);
    if (!this.talking) b.gazeAt = this.gaze();
    if (this.talking) return;
    if (this.t - this.talkEndedAt < 20) return;            // a moment after talking: she stays where she is
    if (this.act === "talk") { this.act = null; this.until = 0; this.d.motion.release = {}; }
    // sleep
    if (this.sleeping) {
      if (this.napping ? !modelsAsleep : !this.bedtime()) this.wakeUp();
      return;
    }
    if (this.act === "waking" || this.act === "changing") return;
    if (!r.busy && (this.bedtime() || modelsAsleep)) { this.goToSleep(!this.bedtime()); return; }
    // the day's outfit, once she's up and about
    if (!r.busy && this.dressedDay !== this.day() && h >= 5) { this.dressForTheDay(() => { this.act = null; this.until = 0; }); return; }
    const now = performance.now() / 1000;
    if (r.busy || now < this.until || now < this.pauseUntil) return;
    if (this.act && Math.random() < 0.35) {              // sometimes just a quiet moment where she is
      this.act = null;
      this.pauseUntil = now + rand(15, 50);
      if (r.state === "stand") {
        r.standFree();
        if (Math.random() < 0.15) setTimeout(() => this.d.pastimes?.stretch(), 1200);
      }
      return;
    }
    this.pick();
  }

  private gaze(): THREE.Vector3 | null {
    const r = this.d.roamer;
    const page = this.d.pastimes?.lookAt;
    if (page) return page;                                 // reading / sketching: eyes on the page
    const head = r.head;
    if (r.state === "walk") return head.clone().add(new THREE.Vector3(Math.sin(r.yaw) * 2, -0.25, Math.cos(r.yaw) * 2));
    if (r.state === "lean" || r.place === "window") return new THREE.Vector3(r.meta.window.x, 1.45, -4);
    if (r.place === "shelf") return new THREE.Vector3(r.pos.x + 0.3, 1.2, r.meta.walls.back_z);
    if (r.place === "plant") return new THREE.Vector3(r.pos.x - 0.6, 0.6, r.pos.z - 0.3);
    if (r.state === "sit" && this.act === "sofa") return new THREE.Vector3(r.pos.x + 0.6, 0.9, 1.5);
    return null;                                           // looking at you
  }

  get busyMoving() { return this.moving; }
}

/** While she talks sitting down: her head mostly Behaviour's (looking at you, nodding). */
const TALK_HEAD: Partial<Record<string, number>> = { neck: 0.7, head: 0.8 };

export type { Place };
