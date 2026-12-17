/**
 * Sanae's avatar: a VRM character that follows Sanae over the dashboard WebSocket (see behaviour.ts
 * for what it does in each state and link.ts for the connection). URL options (the desktop window,
 * sanae/avatar, fills them in from config.yaml):
 *   ?fps=90      frame-rate cap; 0 = every screen refresh (a cap that doesn't divide the refresh
 *                rate, e.g. 60 on a 144 Hz screen, makes motion judder)
 *   ?asleep_fps=30 / ?busy_fps=30   while the models sleep / while Whisper transcribes
 *   ?ws=...      Sanae's event WebSocket;  ?lipsync_ms=80  mouth delay vs the event
 *   ?standalone=1  don't close when Sanae is gone
 *   ?frame=upper upper body (default) or full
 *   ?tex=1024    shrink textures larger than this (0 = keep the originals)
 *   ?scale=2     render at this many pixels per screen pixel (supersampling: cleaner hair and edges)
 *   ?snapshot=1  save one rendered frame (just this canvas, not the screen) via the window, for checks
 *   ?debug=1     on-screen stats (fps, draw calls, triangles, GPU name)
 *   ?model=...   VRM to load (default avatar/model.vrm)
 *   ?bubble=84   px strip above her for the speech bubble (0 = no bubbles)
 *   ?close_asleep=8  models asleep this long (s) -> close the window (0 = never); Sanae reopens it
 *   ?season=0    no seasonal looks (hats, clips, late-night bun, sleepy eyes; see season.ts)
 *   ?hats=0      seasonal looks without the holiday hats
 *   ?date=2026-10-31T23:30   pretend it's then (seasonal looks, for checks)
 *   ?stage=1     her own screen (a small second display she fills): a background, no outline,
 *                touch friendly (tap = talk, double tap = the Sanae app)
 * Mouse: a click on him = talk to Sanae (like the wake word), a double click opens the Sanae app, a drag
 * moves him (the window remembers where). When the pointer is near, he looks at it.
 * Every 2 s the stats are also handed to the desktop window (window.pywebview.api.report) so the
 * benchmark can read them.
 */
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { VRM, VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";
import { Behaviour, modeOf } from "./behaviour";
import { GESTURES, REST, TALK, type GestureName, type TalkName } from "./gesture";
import { connect } from "./link";
import { nameMorphs } from "./face";
import { Bubble } from "../live2d/bubble";
import { Season } from "./season";
import { Room, sunElevation, type RoomSpec } from "./room";
import { Plates } from "./plates";
import { Mind, type Weather } from "./mind";
import { Blanket } from "./blanket";
import { makeLifelike } from "./lifelike";
import { HairAir } from "./hair";
import { closet, wear, Wardrobe, type Kind } from "./wardrobe";
import { Motion } from "./motion";
import { RoomView, Roamer, type Place } from "./roam";
import { WeatherMood } from "./weather";
import { Hangout } from "./hangout";
import { Pastimes } from "./pastimes";

const params = new URLSearchParams(location.search);
const LOOK = params.get("look") ?? "toon";           // "3d": lit like a real figure (lifelike.ts)
let materialKinds: string[] = [];
const FPS = Number(params.get("fps") ?? 90);
const ASLEEP_FPS = Number(params.get("asleep_fps") ?? 30);
const BUSY_FPS = Number(params.get("busy_fps") ?? 60);
const WS = params.get("ws") || "ws://127.0.0.1:8765/api/ws";
const LIPSYNC_MS = Number(params.get("lipsync_ms") ?? 80);
const STANDALONE = params.get("standalone") === "1";
const FRAME = params.get("frame") || "upper";
const SNAPSHOT = params.get("snapshot") === "1";
const TEX = Number(params.get("tex") || 0);
const DEBUG = params.get("debug") === "1";
// mv = the model file's time: WebView2 caches the .vrm too, so a rebuilt model would never show
const MODEL = (params.get("model") || "avatar/model.vrm") + (params.get("mv") ? `?v=${params.get("mv")}` : "");
const SCALE = Number(params.get("scale") || 2);
const BUBBLE = Number(params.get("bubble") || 0);
const CLOSE_ASLEEP_S = Number(params.get("close_asleep") || 0);
const SEASON = params.get("season") !== "0";
const HATS = params.get("hats") !== "0";
const FAKE_DATE = params.get("date") ? new Date(params.get("date") as string) : null;
const STAGE = params.get("stage") === "1";
// her screen beside the laptop: +1 = the laptop is to the right of her screen, -1 = to the left
const SIDE = params.get("side");
const TOWARD = STAGE ? (SIDE === "left" ? 1 : SIDE === "right" ? -1 : 0) : 0;
if (STAGE) {
  document.body.classList.add("stage");
  window.addEventListener("contextmenu", (e) => e.preventDefault());    // a long press on the touch screen
  // her room follows the time of day (day / evening / night), checked every 5 minutes
  const tint = () => {
    const h = (FAKE_DATE ?? new Date()).getHours();
    document.body.dataset.sky = h >= 7 && h < 17 ? "day" : h >= 17 && h < 20 ? "evening" : "night";
  };
  tint();
  setInterval(tint, 300_000);
}
if (DEBUG) document.body.classList.add("debug");

// ----- renderer: transparent, low-power GPU preferred, supersampled (the window is small) -----
const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, powerPreference: "low-power" });
renderer.setClearColor(0x000000, 0);
renderer.setPixelRatio(window.devicePixelRatio * SCALE);
// the canvas sits below the bubble strip
// her own screen: the room fills the window and the bubble floats over it
const CANVAS_TOP = STAGE ? 0 : BUBBLE;
const viewH = () => Math.max(1, window.innerHeight - CANVAS_TOP);
renderer.setSize(window.innerWidth, viewH());
renderer.outputColorSpace = THREE.SRGBColorSpace;
Object.assign(renderer.domElement.style, { position: "fixed", left: "0", top: `${CANVAS_TOP}px`, height: `${viewH()}px`, zIndex: "2" });
document.body.appendChild(renderer.domElement);
const bubble = BUBBLE > 0 ? new Bubble(document.body, BUBBLE) : null;

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(22, window.innerWidth / viewH(), 0.05, 20);
camera.position.set(0, 1.28, 2.6);
camera.lookAt(0, 1.18, 0);

/** Point the camera at the model: from the top of the head down to the waist ("upper") or most of it. */
function frameModel(v: VRM) {
  if (roomView) return;                         // her walk-around room has its own fixed camera
  v.scene.updateMatrixWorld(true);
  const head = v.humanoid.getNormalizedBoneNode("head")?.getWorldPosition(new THREE.Vector3());
  const top = (head?.y ?? 1.45) + 0.28;                           // head bone sits at the base of the skull
  // metres of the body in view; her own screen shows more of her room
  const span = FRAME === "full" ? top - 0.35 : STAGE ? 0.95 : 0.72;
  const centre = STAGE ? top - 0.38 : top - span / 2;      // her own screen: head high, room above her
  const dist = span / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)));
  // her own screen: she sits in the third away from the laptop, so the room in front of her faces it
  const shift = TOWARD * 0.58 * (span / 2) * camera.aspect;     // 2/3 clipped her sleeve
  camera.position.set(shift, centre + 0.05, dist);
  camera.lookAt(shift, centre, 0);
}
const ambient = new THREE.AmbientLight(0xffffff, 0.9);
scene.add(ambient);
const sun = new THREE.DirectionalLight(0xffffff, 1.6);
sun.position.set(0.6, 1.8, 2.2);
scene.add(sun);

window.addEventListener("resize", () => {
  if (!roomView) {                              // (the walk-around room's camera is its render's)
    camera.aspect = window.innerWidth / viewH();
    camera.updateProjectionMatrix();
  }
  renderer.setSize(window.innerWidth, viewH());
  renderer.domElement.style.height = `${viewH()}px`;
  if (vrm && TOWARD && !roomView) frameModel(vrm);   // her place depends on the screen's shape
});

// ----- the model -----
let vrm: VRM | null = null;
let behaviour: Behaviour | null = null;
let motion: Motion | null = null;
// her room as a place to walk around in (roam.ts): set up when both the room and her model are loaded
let roomView: RoomView | null = null;
let roamer: Roamer | null = null;
let mind: Mind | null = null;
let talkForce: boolean | null = null;          // checks: pretend she's being talked to
let weatherNow: Weather = null;
let weatherMood: WeatherMood | null = null;
let pastimes: Pastimes | null = null;
// checks: ?weather={"now":95,"code":0,"wind":30} pretends that's the weather
const FAKE_WEATHER: Weather = params.get("weather") ? JSON.parse(params.get("weather") as string) : null;
if (FAKE_WEATHER) weatherNow = FAKE_WEATHER;
let roomLat = 33.4255, roomLon = -111.94;
const ROAM = params.get("roam");               // "1": load room3d without the window's api (checks)
function startRoaming() {
  if (!roomView || !vrm || !motion || roamer) return;
  scene.remove(vrm.scene);
  roamer = new Roamer(vrm, motion, roomView.meta);
  scene.add(roamer.body);
  sun.target = roamer.body;                     // her shadow follows her
  const sc = sun.shadow.camera;
  sc.left = -1.1; sc.right = 1.1; sc.top = 1.3; sc.bottom = -1.3; sc.near = 0.1; sc.far = 12;
  sc.updateProjectionMatrix();
  roamer.ready();                                // she stands in her own pose until she goes somewhere
  pastimes = new Pastimes(vrm, motion, behaviour!, scene);
  weatherMood = new WeatherMood({
    roamer, motion, behaviour: behaviour!, camera, scene, hair: hairAir,
    weather: () => weatherNow, now: () => FAKE_DATE ?? new Date(),
    talking: () => mind?.act === "talk" || modeOf(link) !== "idle", sleeping: () => !!mind?.sleeping,
  });
  if (ROAM === "1" && params.get("mind") !== "1") return;      // checks drive her by hand
  const r = roamer, v = vrm, m = motion, b = behaviour!;
  const refresh = () => { if (!FAKE_WEATHER) api()?.weather?.().then((w) => { weatherNow = w; }).catch(() => {}); };
  refresh();
  setInterval(refresh, 30 * 60_000);
  mind = new Mind({
    roamer: r, motion: m, behaviour: b, blanket: new Blanket(scene), camera,
    now: () => FAKE_DATE ?? new Date(),
    sunElevation: (d) => sunElevation(d, roomLat, roomLon),
    weather: () => weatherNow,
    hold: (s) => api()?.hold?.(s),
    dailyOutfit: async () => (await api()?.daily_outfit?.(closet(v).outfit)) ?? "",
    wearing: () => WORN.outfit,
    dress: (name) => { WORN.outfit = wear(v, "outfit", name); },
    pastimes: pastimes!,
  });
}
let season: Season | null = null;
function updateSeason() {
  const look = season?.update() ?? null;
  if (behaviour) behaviour.drowsy = look?.drowsy ?? 0;
}
setInterval(updateSeason, 60_000);          // a new day / midnight changes the look

type Api = {
  cursor?: () => Promise<[number, number, number, number] | null>;
  room?: () => Promise<RoomSpec>; room_version?: () => Promise<number>;
  listen?: () => void; open_app?: () => void; reset_position?: () => void;
  busy?: (b: boolean) => void; hide?: () => void; show?: () => void; activity?: (b: boolean) => void;
  report?: (x: unknown) => void; shape?: (cols: number, rows: number, runs: number[][]) => void; snapshot?: (x: string, mode?: string) => void; toggle?: () => void; close?: () => void;
  wear?: (kind: string, name: string) => void;
  hold?: (seconds: number) => void; share?: () => Promise<boolean>; daily_outfit?: (available: string[]) => Promise<string>; weather?: () => Promise<Weather> };
const api = (): Api | undefined => (window as unknown as { pywebview?: { api?: Api } }).pywebview?.api;

const link = connect(WS, LIPSYNC_MS, {
  onWake: () => behaviour?.wake(),
  onToggle: () => api()?.toggle?.(),
  onOfflineLong: () => { if (!STANDALONE) api()?.close?.(); },
  onGesture: (name) => behaviour?.gesture(name),
  onRelease: (name) => behaviour?.release(name),
  onReset: () => api()?.reset_position?.(),
  onBusy: (b) => api()?.busy?.(b),                // the window pins him to the E-cores while Whisper works
  onMood: (m) => behaviour?.setMood(m),
  onHide: () => { behaviour?.gesture("wave"); setTimeout(() => api()?.hide?.(), 1800); },   // a little wave goodbye
  onShow: () => { api()?.show?.(); behaviour?.wake(); setTimeout(() => behaviour?.gesture("wave"), 250); },
  onEmotion: (emotion, gestures) => {
    behaviour?.setEmotion(emotion, 7000);
    setTimeout(() => gestures.forEach((g) => { if (g in GESTURES) behaviour?.gesture(g as GestureName); }), 300);
  },
  onListen: (mode, until) => { micLive = mode === "conversation"; micLiveUntil = until; },
  onRest: (emotion) => behaviour?.setResting(emotion),
});
let micLive = false;           // conversation window: she's listening without the wake word
let micLiveUntil = 0;

// Hidden (tray toggle, or a fullscreen game in front): stop drawing entirely
let hidden = false;
let captureLabel = "";
(window as unknown as { sanaeAvatar: unknown }).sanaeAvatar = {
  materials: () => materialKinds,
  // checks: where a bone is in the world (raw = the drawn skeleton), e.g. bone("leftToes")
  bone: (name: string, raw = true) => {
    const h = vrm?.humanoid, n = raw ? h?.getRawBoneNode(name as never) : h?.getNormalizedBoneNode(name as never);
    return n ? n.getWorldPosition(new THREE.Vector3()).toArray().map((x) => +x.toFixed(3)) : null;
  },
  wear: (kind: Kind, name: string) => (vrm ? (WORN[kind] = wear(vrm, kind, name)) : null),
  // checks: play one of her body animations (anims/<name>.json), or stop
  play: async (name: string, opts = {}) => (motion && (await motion.load(name)) ? motion.play(name, opts) : false),
  stopMotion: () => motion?.stop(),
  weather: (what?: "fan" | "hug" | "sweat", w?: Weather) => {
    if (w !== undefined) weatherNow = w;
    if (what) weatherMood?.react(what);
    return weatherMood?.last ?? null;
  },
  // checks: "read" / "draw" / "stretch" / "stop"
  pastime: (what: string) => { if (what === "stretch") pastimes?.stretch(); else if (what === "stop") pastimes?.stop(); else pastimes?.start(what as "read" | "draw"); return pastimes?.now ?? null; },
  // checks: a tap at window pixels (what it did), or where a tap would land ("head" / "body" / null)
  tap: (x: number, y: number) => { hangout?.tap(x, y); return hangout?.last ?? null; },
  hit: (x: number, y: number) => hangout?.where(x, y) ?? null,
  mind: () => mind && { act: mind.act, sleeping: mind.sleeping, energy: mind.energy, blanket: mind["d"].blanket.spread },
  talkTo: (on: boolean | null) => { talkForce = on; },
  // checks: her room. ("go", "window") / ("sit") / ("lie") / ("lean") / ("up") / ("face", yaw) / ("at", x, z, yaw)
  roam: (what: string, a?: string | number, b?: number, c?: number) => {
    if (!roamer) return null;
    if (what === "go") roamer.goTo(a as Place);
    else if (what === "sit") roamer.sit();
    else if (what === "lie") roamer.lieDown();
    else if (what === "lean") roamer.leanAtWindow();
    else if (what === "up") roamer.getUp(() => motion?.play("idle"));
    else if (what === "face") roamer.turnTo(Number(a));
    else if (what === "at") { roamer.pos = { x: Number(a), z: Number(b) }; roamer.yaw = Number(c ?? 0); }
    return { state: roamer.state, place: roamer.place, pos: roamer.pos, yaw: roamer.yaw };
  },
  motion: () => (motion ? { name: motion.name, time: motion.time, done: motion.done, hipsHeight: motion.hipsHeight } : null),
  closet: () => (vrm ? closet(vrm) : null),
  wardrobe: (open = true) => wardrobe?.toggle(open),
  camera: () => ({ pos: camera.position.toArray(), fov: camera.fov, aspect: camera.aspect, top: vrm ? (vrm.humanoid.getNormalizedBoneNode("head")?.getWorldPosition(new THREE.Vector3()).y ?? 0) + 0.28 : null }),
  setHidden: (h: boolean) => { hidden = h; },
  peek: (side: string) => behaviour?.setPeek(side),
  emotion: (e: string, ms = 60000) => behaviour?.setEmotion(e, ms),
  rest: (e: string) => behaviour?.setResting(e),
  // for checks: dress for a date ("2026-12-24T23:30"), or null = today
  season: (iso: string | null) => {
    if (!season) return null;
    season.setDate(iso ? new Date(iso) : null);
    updateSeason();
    return season.look;
  },
  bubble: (text: string, seconds = 3) => {          // for checks: show a line in the bubble
    const env = Array.from({ length: Math.round(seconds * 60) }, () => 0.5);
    link.speech = { env, vis: [], rate: 60, duration: seconds, startAt: performance.now(), text, id: Date.now() };
    setTimeout(() => { link.speech = null; }, seconds * 1000 + 100);
  },
  // for checks: play / freeze a gesture, look at a point, save the next frame (canvas only)
  gesture: (name: GestureName) => behaviour?.gesture(name),
  freeze: (name: GestureName | null, age = 0) => behaviour?.freeze(name, age),
  look: (x: number | null, y = 0) => { lookOverride = x === null ? null : [x, y]; },
  turn: (radians: number) => { if (vrm) vrm.scene.rotation.y = radians; },   // side / back views for checks
  scene: () => vrm?.scene ?? null,              // for checks in a headless page (materials, meshes)
  capture: (label: string) => { captureLabel = label; },
  defs: GESTURES,
  talks: TALK,
  morph: (suffix: string | null, w = 1) => (vrm && behaviour ? behaviour.face.hold(vrm, suffix, w) : -1),
  talk: (name: TalkName | null, beat = 0) => behaviour?.holdTalk(name, beat),
  mood: (kind: "pleased" | "sorry") => behaviour?.setMood(kind),
  // frame timing: start recording, then read [time, work ms] per drawn frame; switch parts off to compare
  timing: (on: boolean) => { const out = timings; timings = []; timingOn = on; return out; },
  switches: (s: Partial<typeof switches>) => Object.assign(switches, s),
  state: () => ({ mode: modeOf(link), gesture: behaviour?.playing ?? null, talk: behaviour?.talking ?? null, armSpeed: behaviour?.armSpeed ?? 0,
                  emotion: behaviour?.emotion, resting: behaviour?.resting, loaded: !!vrm,
                  bubble: bubble ? { on: bubble.visible, text: bubble.el.textContent } : null }),
};
let lookOverride: [number, number] | null = null;
let timings: number[][] = [];
let timingOn = false;
const switches = { shape: true, cursor: true };
const loadStart = performance.now();
let loadMs = 0;
/** VRM 1.0 models face +Z where VRoid 0.x ones face -Z: her poses (written for 0.x) turned half round. */
let VRM1 = false;
function mirrorPose(v: VRM) {
  for (const name of Object.keys(v.humanoid.humanBones)) {
    const q = v.humanoid.getNormalizedBoneNode(name as never)?.quaternion;
    if (q) q.set(-q.x, q.y, -q.z, q.w);
  }
}

const loader = new GLTFLoader();
loader.register((parser) => new VRMLoaderPlugin(parser));
loader.load(MODEL, (gltf) => {
  const v = gltf.userData.vrm as VRM;
  nameMorphs(gltf.scene, gltf.parser as never);
  VRMUtils.removeUnnecessaryVertices(gltf.scene);
  VRMUtils.combineSkeletons(gltf.scene);
  VRMUtils.rotateVRM0(v);                       // VRoid 0.x models face -Z
  VRM1 = v.meta?.metaVersion === "1";
  v.scene.rotation.y += TOWARD * 0.3;           // her own screen: turned a little toward the laptop
  v.scene.traverse((o) => { o.frustumCulled = false; });
  if (TEX > 0) shrinkTextures(v.scene, TEX);
  sharpenTextures(v.scene);
  if (LOOK === "3d") materialKinds = makeLifelike(v.scene, renderer, scene, sun);
  restPose(v);
  WORN.hair = wear(v, "hair", WORN.hair);
  WORN.outfit = wear(v, "outfit", WORN.outfit);
  WORN.extra = wear(v, "extra", WORN.extra);
  if (STAGE) wardrobe = new Wardrobe(v, WORN, (kind, name) => { WORN[kind] = name; api()?.wear?.(kind, name); });
  hairAir = new HairAir(v);
  frameModel(v);
  scene.add(v.scene);
  vrm = v;
  behaviour = new Behaviour(v, camera, scene);
  if (STAGE) {                                  // her own screen: head pats, pokes, "what's on your mind?"
    const b = behaviour;
    hangout = new Hangout({
      vrm: v, camera, behaviour: b, bubble,
      sleeping: () => !!mind?.sleeping,
      wake: () => mind?.wakeForYou(),
      touched: () => mind?.keepUp(),
      listen: () => { b.wake(); api()?.listen?.(); },
      glance: (x, y = 0) => { lookOverride = x === null ? null : [x, y]; },
      share: async () => (await api()?.share?.()) ?? false,
    });
  }
  motion = new Motion(v);
  startRoaming();
  season = new Season(v, SEASON, FAKE_DATE);
  season.hats = HATS;
  updateSeason();
  loadMs = performance.now() - loadStart;
}, undefined, (err) => { stats.textContent = `couldn't load ${MODEL}: ${err}`; document.body.classList.add("debug"); });

/** Textures above `max` px are redrawn smaller: VRoid exports carry several 2048² maps (~16 MB each on the GPU). */
function shrinkTextures(root: THREE.Object3D, max: number) {
  const done = new Set<THREE.Texture>();
  root.traverse((o) => {
    const mats = (o as THREE.Mesh).material;
    if (!mats) return;
    for (const m of Array.isArray(mats) ? mats : [mats]) {
      for (const value of Object.values(m)) {
        if (!(value instanceof THREE.Texture) || done.has(value)) continue;
        done.add(value);
        const img = value.image as { width: number; height: number } | undefined;
        if (!img || Math.max(img.width, img.height) <= max) continue;
        const k = max / Math.max(img.width, img.height);
        const c = document.createElement("canvas");
        c.width = Math.round(img.width * k);
        c.height = Math.round(img.height * k);
        c.getContext("2d")!.drawImage(value.image as CanvasImageSource, 0, 0, c.width, c.height);
        value.image = c;
        value.needsUpdate = true;
      }
    }
  });
}

/** Anisotropic filtering: textures stay sharp on surfaces seen at an angle (hair, neck, clothes). */
function sharpenTextures(root: THREE.Object3D) {
  const max = renderer.capabilities.getMaxAnisotropy();
  root.traverse((o) => {
    const mats = (o as THREE.Mesh).material;
    if (!mats) return;
    for (const m of Array.isArray(mats) ? mats : [mats]) {
      for (const value of Object.values(m)) {
        if (value instanceof THREE.Texture && value.anisotropy !== max) {
          value.anisotropy = max;
          value.needsUpdate = true;
        }
      }
    }
  });
}

/** Arms down from the T-pose the model is exported in. */
function restPose(v: VRM) {
  const h = v.humanoid;
  for (const [bone, r] of Object.entries(REST)) h.getNormalizedBoneNode(bone as never)?.rotation.set(...r);
}

// ----- loop with a frame cap -----
const clock = new THREE.Clock();
// what she wears: hairstyle + outfit (wardrobe.ts); the window remembers the last pick
const WORN: Record<Kind, string> = { hair: params.get("hair") || "long", outfit: params.get("outfit") || "varsity", extra: params.get("extra") || "none" };
let wardrobe: Wardrobe | null = null;
let hangout: Hangout | null = null;
let hairAir: HairAir | null = null;
let last = 0;
let cap = FPS;

/** The frame cap right now: lower while the models sleep or Whisper needs the CPU. */
function currentCap(): number {
  if (modeOf(link) === "asleep") return ASLEEP_FPS;
  if (link.sttBusy) return BUSY_FPS;
  return FPS;
}
let wasActive = false;
let asleepSince = 0;
let frames = 0;
let fps = 0;
let fpsAt = performance.now();
let frameMsSum = 0;
let statFrames = 0;

function frame(now: number) {
  requestAnimationFrame(frame);
  cap = currentCap();
  const minGap = cap > 0 ? 1000 / cap : 0;
  if (hidden || document.hidden || (minGap && now - last < minGap - 1)) return;   // over the cap / hidden
  last = now;
  const t0 = performance.now();
  const dt = Math.min(clock.getDelta(), 0.1);
  const mode = modeOf(link);
  if (micLive && Date.now() > micLiveUntil) micLive = false;
  // "go to sleep": she dozes off, then (avatar.close_when_asleep) the window closes to free its memory;
  // Sanae opens it again when the models wake up
  if (CLOSE_ASLEEP_S > 0 && link.online && link.asleep) {
    asleepSince ||= now;
    if (now - asleepSince > CLOSE_ASLEEP_S * 1000) { asleepSince = Infinity; api()?.close?.(); }
  } else if (asleepSince !== Infinity) asleepSince = 0;
  bubble?.update(mode, link, now);
  if (STAGE && bubble?.visible && vrm) {                  // her own screen: keep it over her head
    const head = vrm.humanoid.getNormalizedBoneNode("head");
    if (head) {
      const p = head.getWorldPosition(new THREE.Vector3()).add(new THREE.Vector3(0, 0.26, 0)).project(camera);
      bubble.placeAt((p.x + 1) / 2 * window.innerWidth, (1 - p.y) / 2 * window.innerHeight);
    }
  }
  // tell the window when she's busy (talking, listening, thinking, a bubble or gesture): tucked in at a screen edge she peeks out
  const active = (mode !== "idle" && mode !== "asleep") || micLive || !!bubble?.visible || !!behaviour?.gesturing;
  if (active !== wasActive) { wasActive = active; api()?.activity?.(active); }
  if (vrm && behaviour) {
    behaviour.update(modeOf(link), link, dt);
    if (mind) {
      mind.setTalking(talkForce ?? (mode === "listening" || mode === "thinking" || mode === "speaking" || micLive));
      mind.update(dt, !!link.asleep);                         // what she feels like doing (her own screen)
    }
    weatherMood?.update(dt);                                    // hot, cold, rain, wind (weather.ts)
    if (!mind) pastimes?.update(dt);                            // (checks without the mind: the mind updates it)
    roamer?.update(dt);                                         // where she is in her room, what her body does
    motion?.update(dt);                                         // walking, sitting...: over Behaviour's pose
    // expressions, look-at, spring bones (hair). Soft hair springs overshoot on long steps (a slow frame,
    // a busy GPU), so long frames are split into ~60 Hz steps
    hairAir?.update(clock.elapsedTime);
    const steps = Math.min(6, Math.ceil(dt * 60 - 0.01));
    for (let i = 0; i < steps; i++) {
      if (VRM1) mirrorPose(vrm);                                // her poses are written for VRM 0.x bones
      vrm.update(dt / steps);
      if (VRM1) mirrorPose(vrm);
    }
    behaviour.face.apply();                                     // after vrm.update: brows, eyes, mouth corners
  }
  if (roomView && roamer) { roomView.follow(roamer.head); roomView.update(dt); }
  renderer.render(scene, camera);
  if (vrm && behaviour && switches.shape && !STAGE) {         // her own screen: the whole window is hers
    if (behaviour.armSpeed > ARMS_FAST) {        // arms on the move: the whole window, so nothing is clipped
      if (now > wholeUntil) sendWhole();
      wholeUntil = now + 400;
    }
    if (now - shapeAt > SHAPE_EVERY) sendShape(now);
  }
  if (SNAPSHOT && vrm && clock.elapsedTime > 3) snapOnModeChange();
  if (captureLabel) {
    api()?.snapshot?.(renderer.domElement.toDataURL("image/png"), captureLabel);
    captureLabel = "";
  }
  if (timingOn) timings.push([now, performance.now() - t0]);
  frameMsSum += performance.now() - t0;
  statFrames++;
  frames++;
  if (now - fpsAt >= 1000) {
    fps = (frames * 1000) / (now - fpsAt);
    frames = 0;
    fpsAt = now;
  }
}
requestAnimationFrame(frame);

// ----- her own screen: her room (furniture from data/room.json), its sky and light kept to the clock -----
if (STAGE) {
  let tries = 0;
  let room: Room | null = null;
  let version = -1;
  const build = async (a: Api) => {
    const next = new Room(await a.room!(), TOWARD || 1);
    if (FAKE_DATE) next.update(FAKE_DATE);
    if (room) { scene.remove(room.group); room.dispose(); }
    room = next;
    scene.add(room.group);
  };
  const loadRoom3d = async (lat: number, lon: number) => {
    roomLat = lat; roomLon = lon;
    roomView = await RoomView.load("room3d", camera, scene, lat, lon);
    if (!roomView) return false;
    const tick = () => roomView?.tick(FAKE_DATE ?? new Date(), { ambient, key: sun });
    tick();
    setInterval(tick, 60_000);
    startRoaming();
    return true;
  };
  const loadRoom = async () => {
    const a = api();
    if (!a?.room) { if (++tries < 100) setTimeout(loadRoom, 200); return; }   // pywebview's api comes a moment later
    // the room she walks around in (room3d), else the realistic pictures, else the simple 3D one
    try {
      const spec = await a.room!();
      if (await loadRoom3d(spec.latitude, spec.longitude)) return;
      const plates = await Plates.load("room", TOWARD === -1, spec.latitude, spec.longitude);
      if (plates) {
        const tick = () => plates.update(FAKE_DATE ?? new Date(), { ambient, key: sun });
        tick();
        setInterval(tick, 60_000);
        return;
      }
    } catch (e) {
      console.warn("room pictures", e);
    }
    try {
      version = (await a.room_version?.()) ?? 0;
      await build(a);
    } catch (e) {
      console.warn("room", e);
    }
    setInterval(() => room?.update(FAKE_DATE ?? new Date()), 60_000);
    setInterval(async () => {                    // she was asked to add or take out something: rebuild
      try {
        const v = (await a.room_version?.()) ?? version;
        if (v !== version) { version = v; await build(a); }
      } catch (e) {
        console.warn("room", e);
      }
    }, 5_000);
  };
  if (ROAM === "1") loadRoom3d(33.42, -111.94);   // checks: no window api
  else loadRoom();
}

// ----- her own screen: no mouse; while idle, now and then a glance over at the laptop -----
let glanceUntil = 0;
let nextGlance = performance.now() + 15_000 + Math.random() * 30_000;
function stageGaze() {
  const now = performance.now();
  if (!TOWARD || modeOf(link) !== "idle") { behaviour?.setCursor(null); return; }   // talking: she looks at you
  if (now > nextGlance) {
    glanceUntil = now + 1200 + Math.random() * 1300;
    nextGlance = now + 25_000 + Math.random() * 45_000;
  }
  behaviour?.setCursor(now < glanceUntil ? TOWARD * 1.3 : null, 0);
}

// ----- the mouse: he looks at it when it's near -----
const head = new THREE.Vector3();
let cursorBusy = false;
setInterval(async () => {
  const a = api();
  if (!behaviour || !vrm || hidden || cursorBusy) return;
  if (lookOverride) { behaviour.setCursor(lookOverride[0], lookOverride[1]); return; }
  if (STAGE) { stageGaze(); return; }           // her own screen: the mouse is almost never there
  if (!a?.cursor || !switches.cursor || modeOf(link) === "asleep") return;
  cursorBusy = true;
  try {
    const c = await a.cursor();                   // pointer relative to the window, and its size (screen px)
    if (!c) { behaviour.setCursor(null); return; }
    const [cx, cy, w, h] = c;
    vrm.humanoid.getNormalizedBoneNode("head")?.getWorldPosition(head);
    head.y += 0.08;                               // eyes, not the base of the skull
    head.project(camera);
    const top = (BUBBLE / window.innerHeight) * h;   // the canvas starts below the bubble strip
    const hx = ((head.x + 1) / 2) * w, hy = top + ((1 - head.y) / 2) * (h - top);
    const x = (cx - hx) / h, y = (cy - hy) / h;   // in window heights
    behaviour.setCursor(Math.hypot(x, y) < 3.5 ? x : null, y);
  } catch {
    /* window closing */
  } finally {
    cursorBusy = false;
  }
}, 50);

// ----- clicks: one = talk to Sanae, two = open the app; a drag (pywebview moves the window) is neither -----
let down: { x: number; y: number; at: number } | null = null;
let clickTimer = 0;
window.addEventListener("mousedown", (e) => { if (e.button === 0) down = { x: e.screenX, y: e.screenY, at: performance.now() }; });
window.addEventListener("mouseup", (e) => {
  if (e.button !== 0 || !down) return;
  const moved = Math.hypot(e.screenX - down.x, e.screenY - down.y);
  const quick = performance.now() - down.at < 400;
  down = null;
  if (moved > 4 || !quick) return;
  if ((e.target as HTMLElement | null)?.closest?.("#wardrobe, #wardrobe-btn, #mind-btn")) return;   // buttons of their own
  if (bubble?.visible && (e.target as HTMLElement | null)?.closest?.("#bubble")) { bubble.dismiss(); return; }   // click the bubble: away
  if (clickTimer) {                               // second click: a double click
    clearTimeout(clickTimer);
    clickTimer = 0;
    api()?.open_app?.();
    return;
  }
  const at = { x: e.clientX, y: e.clientY };
  clickTimer = window.setTimeout(() => {
    clickTimer = 0;
    if (hangout) { hangout.tap(at.x, at.y); return; }   // her own screen: where you tapped matters (hangout.ts)
    behaviour?.wake();
    api()?.listen?.();
  }, 280);
});

// ----- outline: the window only takes clicks where Sanae is drawn -----
// Ten times a second he is drawn again into a tiny off-screen picture (one pixel per SHAPE_CELL
// screen px), read back without waiting for the GPU (reading the real canvas stalled a frame each
// time: the "lag"). Cells he covers in the last half second, grown by SHAPE_GROW cells, go to the
// window as runs per row, and the window clips itself to them: clicks anywhere else reach what's
// behind. While his arms move fast (a wave, a shrug, hands coming up to talk) the outline can't
// keep up, so the whole window is kept until they settle.
const SHAPE_CELL = 4;
const SHAPE_GROW = 2;
const SHAPE_EVERY = 100;           // ms
const SHAPE_KEEP = 500;            // ms of recent outlines kept together (small movements stay inside)
const ARMS_FAST = 1.2;             // rad/s
const mask = new THREE.WebGLRenderTarget(1, 1);
const maskMaterial = new THREE.MeshBasicMaterial();   // only coverage matters: the cheapest shader
let maskBuf = new Uint8Array(4);
let maskBusy = false;
let shapeAt = 0;
let wholeUntil = 0;
let lastShape = "-";
let recent: { at: number; solid: Uint8Array }[] = [];

function sendWhole() {
  lastShape = "whole";
  recent = [];
  api()?.shape?.(0, 0, []);                        // no runs = the whole window
}

function sendShape(now: number) {
  shapeAt = now;
  const a = api();
  if (!a?.shape || maskBusy || now < wholeUntil) return;
  const cols = Math.ceil(window.innerWidth / SHAPE_CELL);
  const rows = Math.ceil(window.innerHeight / SHAPE_CELL);
  const off = Math.round(BUBBLE / SHAPE_CELL);       // the canvas starts this many cells down
  const crows = Math.max(1, rows - off);
  if (mask.width !== cols || mask.height !== crows) {
    mask.setSize(cols, crows);
    maskBuf = new Uint8Array(cols * crows * 4);
    recent = [];
  }
  renderer.setRenderTarget(mask);
  scene.overrideMaterial = maskMaterial;
  renderer.render(scene, camera);
  scene.overrideMaterial = null;
  renderer.setRenderTarget(null);
  maskBusy = true;
  renderer.readRenderTargetPixelsAsync(mask, 0, 0, cols, crows, maskBuf).then((px) => {
    maskBusy = false;
    const solid = new Uint8Array(cols * rows);
    for (let y = 0; y < crows; y++)                 // the render target's rows run bottom-up
      for (let x = 0; x < cols; x++)
        if (px[((crows - 1 - y) * cols + x) * 4 + 3] > 10 && y + off < rows) solid[(y + off) * cols + x] = 1;
    if (bubble?.visible) {                          // the bubble takes clicks (and is drawn) too
      const r = bubble.el.getBoundingClientRect(), res = 1 / SHAPE_CELL;
      for (let y = Math.max(0, Math.floor(r.top * res)); y < Math.min(rows, Math.ceil(r.bottom * res) + 2); y++)
        for (let x = Math.max(0, Math.floor(r.left * res)); x < Math.min(cols, Math.ceil(r.right * res)); x++) solid[y * cols + x] = 1;
    }
    const t = performance.now();
    recent = recent.filter((r) => t - r.at < SHAPE_KEEP);
    recent.push({ at: t, solid });
    const grown = new Uint8Array(cols * rows);
    for (const r of recent)
      for (let y = 0; y < rows; y++)
        for (let x = 0; x < cols; x++) {
          if (!r.solid[y * cols + x]) continue;
          for (let dy = -SHAPE_GROW; dy <= SHAPE_GROW; dy++)
            for (let dx = -SHAPE_GROW; dx <= SHAPE_GROW; dx++) {
              const yy = y + dy, xx = x + dx;
              if (yy >= 0 && yy < rows && xx >= 0 && xx < cols) grown[yy * cols + xx] = 1;
            }
        }
    const runs: number[][] = [];
    for (let y = 0; y < rows; y++) {
      let start = -1;
      for (let x = 0; x <= cols; x++) {
        const on = x < cols && grown[y * cols + x] === 1;
        if (on && start < 0) start = x;
        if (!on && start >= 0) { runs.push([y, start, x]); start = -1; }
      }
    }
    const key = runs.join(";");
    if (key === lastShape || performance.now() < wholeUntil) return;
    lastShape = key;
    a.shape!(cols, rows, runs);
  }).catch(() => { maskBusy = false; });
}

// ?snapshot=1: one picture of the canvas per mode, once the pose has settled (for checks)
const snapped = new Set<string>();
let modeSince = { mode: "", at: 0 };
function snapOnModeChange() {
  const mode = modeOf(link);
  if (mode !== modeSince.mode) modeSince = { mode, at: performance.now() };
  const settle = mode === "speaking" ? 400 : mode === "asleep" ? 2500 : 1200;
  const a = api();
  if (!a?.snapshot || snapped.has(mode) || performance.now() - modeSince.at < settle) return;
  snapped.add(mode);
  a.snapshot(renderer.domElement.toDataURL("image/png"), mode);  // right after render: the buffer is still there
}

// ----- stats -----
const stats = document.getElementById("stats")!;
function gpuName(): string {
  const gl = renderer.getContext();
  const ext = gl.getExtension("WEBGL_debug_renderer_info");
  return ext ? String(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL)) : "unknown";
}
const gpu = gpuName();
let reported = 0;

setInterval(() => {
  const info = renderer.info;
  const s = {
    fps: hidden ? 0 : Math.round(fps * 10) / 10,
    hidden,
    cap,
    mode: modeOf(link),
    online: link.online,
    cpu_ms_per_frame: Math.round((frameMsSum / Math.max(1, statFrames)) * 100) / 100,
    draw_calls: info.render.calls,
    triangles: info.render.triangles,
    textures: info.memory.textures,
    geometries: info.memory.geometries,
    gpu,
    tex_limit: TEX,
    load_ms: Math.round(loadMs),
    loaded: !!vrm,
    size: [window.innerWidth, window.innerHeight, renderer.getPixelRatio()],
  };
  frameMsSum = 0;
  statFrames = 0;
  stats.textContent = `fps ${s.fps}/${s.cap || "refresh"}  ${s.cpu_ms_per_frame} ms cpu  ${s.mode}${s.online ? "" : " (offline)"}\ncalls ${s.draw_calls}  tris ${s.triangles}\ntex ${s.textures} (limit ${TEX || "none"})\n${gpu}`;
  const a = api();
  if (a?.report && performance.now() - reported > 1900) {
    reported = performance.now();
    a.report(s);
  }
}, 500);
