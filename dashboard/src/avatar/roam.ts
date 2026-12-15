/**
 * Her room as a place to live in (her own screen, ?stage=1 with dashboard/public/room3d/ rendered by
 * scripts/room/build_room.py --layout roam).
 *
 * RoomView: the Blender renders of the room (four times of day, cross-faded by the sun) drawn as the
 * background of the 3D scene together with a depth picture, so her body is hidden behind the sofa arm,
 * the lamp or the plant exactly like a real object, for the cost of one full-screen quad. The renders are
 * PAD x larger than the screen: the camera pans a little (setViewOffset on the same crop) to keep her in
 * frame. An invisible floor catches her shadow. The window is see-through: the live sky canvas is behind.
 *
 * Roamer: where she is and what her body does. Places (the window, the sofa, the shelf, "in front of
 * you"), paths around the furniture, and the moves between them: walk, turn, sit down / get up, lie down
 * on the sofa / get up, lean on the window sill. mind.ts decides what she wants to do; this does it.
 */
import * as THREE from "three";
import type { VRM } from "@pixiv/three-vrm";
import { VRMSpringBoneCollider, VRMSpringBoneColliderShapePlane } from "@pixiv/three-vrm";
import { EXRLoader } from "three/examples/jsm/loaders/EXRLoader.js";
import { herLight, TIMES, weights } from "./plates";
import { paintSky, sunElevation } from "./room";
import type { Motion } from "./motion";

export type Box = { name: string; x0: number; z0: number; x1: number; z1: number; top: number };
export type RoomMeta = {
  camera: { pos: number[]; at: number[]; fov_y: number; pad: number; size: [number, number]; crop: [number, number] };
  sofa: { x: number; z: number; x0: number; x1: number; seat_y: number; front_z: number; back_z: number; top: number };
  window: { x: number; w: number; bottom: number; top: number; sill_z: number };
  walls: { x0: number; x1: number; back_z: number; front_z: number };
  obstacles: Box[];
};

const VERT = /* glsl */ `
varying vec2 vUv;
void main() { vUv = uv; gl_Position = vec4(position.xy, 1.0, 1.0); }`;
const FRAG = /* glsl */ `
uniform sampler2D p0, p1, p2, p3, depth;
uniform vec4 w;
uniform vec4 crop;        // offset x, offset y (from the top), crop w, crop h: fractions of the whole render
uniform float near, far;
varying vec2 vUv;
void main() {
  vec2 uv = vec2(crop.x + vUv.x * crop.z, 1.0 - (crop.y + (1.0 - vUv.y) * crop.w));
  vec4 c = texture2D(p0, uv) * w.x + texture2D(p1, uv) * w.y + texture2D(p2, uv) * w.z + texture2D(p3, uv) * w.w;
  float d = texture2D(depth, uv).r;
  // the renders' depth is distance from the camera plane: into this camera's depth buffer
  float ndc = d > 0.01 ? (far + near) / (far - near) - 2.0 * far * near / ((far - near) * d) : 1.0;
  gl_FragDepth = d > 0.01 ? clamp(ndc * 0.5 + 0.5, 0.0, 1.0) : 1.0;
  gl_FragColor = vec4(c.rgb * c.a, c.a);   // the canvas is premultiplied; the window lets the sky through
}`;

export class RoomView {
  readonly sky = document.createElement("canvas");
  private stars: [number, number, number][] = [];
  private mat: THREE.ShaderMaterial;
  readonly quad: THREE.Mesh;
  readonly floor: THREE.Mesh;
  /** pan of the camera inside the bigger render (pixels of the render) */
  private pan = new THREE.Vector2();
  private panGoal = new THREE.Vector2();
  private full: THREE.Vector2;
  private cropPx: THREE.Vector2;

  private constructor(readonly meta: RoomMeta, plates: THREE.Texture[], depth: THREE.Texture,
                      private camera: THREE.PerspectiveCamera, scene: THREE.Scene, private lat: number, private lon: number) {
    for (let i = 0; i < 90; i++) this.stars.push([Math.random(), Math.random() * 0.75, 0.4 + Math.random() * 0.8]);
    Object.assign(this.sky.style, { position: "fixed", inset: "0", width: "100vw", height: "100vh", zIndex: "0" });
    this.sky.width = 512;
    this.sky.height = 512;
    document.body.prepend(this.sky);
    const c = meta.camera;
    this.full = new THREE.Vector2(c.size[0], c.size[1]);
    this.cropPx = new THREE.Vector2(c.crop[0], c.crop[1]);
    this.pan.set((this.full.x - this.cropPx.x) / 2, (this.full.y - this.cropPx.y) / 2);
    this.panGoal.copy(this.pan);
    camera.fov = THREE.MathUtils.radToDeg(2 * Math.atan(Math.tan(THREE.MathUtils.degToRad(c.fov_y) / 2) * c.pad));
    camera.aspect = this.full.x / this.full.y;
    camera.near = 0.05;
    camera.far = 20;
    camera.position.set(c.pos[0], c.pos[1], c.pos[2]);
    camera.lookAt(c.at[0], c.at[1], c.at[2]);
    this.mat = new THREE.ShaderMaterial({
      vertexShader: VERT, fragmentShader: FRAG, depthWrite: true, depthTest: true, depthFunc: THREE.AlwaysDepth, toneMapped: false,
      uniforms: {
        p0: { value: plates[0] }, p1: { value: plates[1] }, p2: { value: plates[2] }, p3: { value: plates[3] },
        depth: { value: depth }, w: { value: new THREE.Vector4(1, 0, 0, 0) }, crop: { value: new THREE.Vector4() },
        near: { value: camera.near }, far: { value: camera.far },
      },
    });
    this.quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), this.mat);
    this.quad.frustumCulled = false;
    this.quad.renderOrder = -10;
    scene.add(this.quad);
    // her shadow on the floor (the floor itself is in the picture)
    this.floor = new THREE.Mesh(new THREE.PlaneGeometry(12, 12), new THREE.ShadowMaterial({ opacity: 0.22 }));
    this.floor.rotation.x = -Math.PI / 2;
    this.floor.position.y = 0.002;
    this.floor.receiveShadow = true;
    this.floor.renderOrder = -5;
    scene.add(this.floor);
    this.applyPan();
  }

  /** The renders and the depth picture, or null if they haven't been made (the page keeps the old room). */
  static async load(base: string, camera: THREE.PerspectiveCamera, scene: THREE.Scene, lat: number, lon: number): Promise<RoomView | null> {
    try {
      const meta = (await (await fetch(`${base}/room.json`)).json()) as RoomMeta;
      const tl = new THREE.TextureLoader();
      const plates = await Promise.all(TIMES.map((t) => tl.loadAsync(`${base}/${t}.png`).catch(() => null)));
      const have = plates.find((p) => p) as THREE.Texture | undefined;
      if (!have) return null;
      const all = plates.map((p) => p ?? have);           // a time not rendered yet: the nearest one stands in
      for (const p of all) { p.colorSpace = THREE.NoColorSpace; p.generateMipmaps = false; p.minFilter = THREE.LinearFilter; }
      const depth = await new EXRLoader().setDataType(THREE.FloatType).loadAsync(`${base}/depth.exr`);
      depth.minFilter = depth.magFilter = THREE.NearestFilter;  // never blend two depths at an edge
      depth.generateMipmaps = false;
      return new RoomView(meta, all, depth, camera, scene, lat, lon);
    } catch (e) {
      console.warn("room3d", e);
      return null;
    }
  }

  private applyPan() {
    const { x: W, y: H } = this.full;
    const { x: cw, y: ch } = this.cropPx;
    this.camera.setViewOffset(W, H, this.pan.x, this.pan.y, cw, ch);
    this.camera.updateProjectionMatrix();
    (this.mat.uniforms.crop.value as THREE.Vector4).set(this.pan.x / W, this.pan.y / H, cw / W, ch / H);
  }

  /** Keep a point (her) inside the middle of the screen, panning slowly. */
  follow(p: THREE.Vector3) {
    const v = p.clone().project(this.camera);              // -1..1 in the current crop
    const { x: W, y: H } = this.full;
    const { x: cw, y: ch } = this.cropPx;
    const sx = this.pan.x + ((v.x + 1) / 2) * cw;           // render pixels
    const sy = this.pan.y + ((1 - v.y) / 2) * ch;
    this.panGoal.set(THREE.MathUtils.clamp(sx - cw / 2, 0, W - cw), THREE.MathUtils.clamp(sy - ch * 0.55, 0, H - ch));
  }

  update(dt: number) {
    const k = 1 - Math.exp(-dt * 0.8);                     // slow, like someone turning their head
    if (this.pan.distanceTo(this.panGoal) > 0.3) { this.pan.lerp(this.panGoal, k); this.applyPan(); }
  }

  /** Every minute: the pictures for the sun's height, the sky in the window, her light. */
  tick(now: Date, lights: { ambient: THREE.AmbientLight; key: THREE.DirectionalLight }) {
    const elev = sunElevation(now, this.lat, this.lon);
    const w = weights(elev);
    (this.mat.uniforms.w.value as THREE.Vector4).set(w.day, w.golden, w.evening, w.night);
    paintSky(this.sky, now, elev, this.stars);
    const [ac, ai, kc, ki] = herLight(w);
    lights.ambient.color.copy(ac);
    lights.ambient.intensity = ai;
    lights.key.color.copy(kc);
    lights.key.intensity = ki;
    // the key light comes from the window by day, from the lamp (left) at night; it casts her shadow
    const dark = w.evening + w.night;
    const win = this.meta.window;
    lights.key.position.set(win.x + 0.6, 2.4, win.top).lerp(new THREE.Vector3(-2.2, 1.6, -1.2), dark).add(new THREE.Vector3(0, 0, 2.5));
  }
}

// ---------------------------------------------------------------------------------------------------
// Moving around

export type Place = "front" | "window" | "sofa" | "shelf" | "middle" | "plant" | "away";
type Vec = { x: number; z: number };
const RADIUS = 0.24;
const LIE_S = 1.8;                                         // seconds to lie down / sit back up
// lying on the sofa: turned (head toward its left arm), moved along the seat, raised (tuned from renders)
// (dx: the hips' place along the seat from its middle; dy: how far the hips sit above the cushion)
export const LIE = { yaw: Math.PI / 2, dx: 0.24, dz: -0.06, dy: -0.01 };
export const LIE_BEND: Record<string, [number, number, number]> = {
  leftUpperLeg: [1.35, 0, 0], rightUpperLeg: [1.2, 0, 0], leftLowerLeg: [-2.25, 0, 0], rightLowerLeg: [-2.05, 0, 0],
  neck: [-0.45, 0, 0], head: [-0.25, 0, 0], spine: [-0.12, 0, 0],
};                                       // how close her body comes to furniture

/** A segment and a box (both on the floor): Liang-Barsky. */
function hits(a: Vec, b: Vec, r: Box): boolean {
  let t0 = 0, t1 = 1;
  const dx = b.x - a.x, dz = b.z - a.z;
  const p = [-dx, dx, -dz, dz];
  const q = [a.x - r.x0, r.x1 - a.x, a.z - r.z0, r.z1 - a.z];
  for (let i = 0; i < 4; i++) {
    if (p[i] === 0) { if (q[i] < 0) return false; continue; }
    const t = q[i] / p[i];
    if (p[i] < 0) { if (t > t1) return false; if (t > t0) t0 = t; } else { if (t < t0) return false; if (t < t1) t1 = t; }
  }
  return t0 < t1;
}

const dist = (a: Vec, b: Vec) => Math.hypot(a.x - b.x, a.z - b.z);

export class Roamer {
  readonly body = new THREE.Group();
  readonly boxes: Box[];
  pos: Vec;
  yaw = 0;
  /** what her body is doing */
  state: "stand" | "walk" | "turn" | "sitting_down" | "sit" | "standing_up" | "lying_down" | "lie" | "getting_up" | "lean" = "stand";
  place: Place | null = "front";
  private path: Vec[] = [];
  private faceAt: number | null = null;
  private then: (() => void) | null = null;
  private seat = { x: 0, z: 0, y: 0 };
  private rootY = 0;
  private sitY = 0;
  private lieT = 0;
  /** where she stands for each place, and which way she faces there (yaw 0 = toward you) */
  readonly spots: Record<Place, { x: number; z: number; yaw: number }>;

  constructor(private vrm: VRM, private motion: Motion, readonly meta: RoomMeta) {
    const m = meta;
    this.boxes = m.obstacles.map((o) => ({ ...o, x0: o.x0 - RADIUS, z0: o.z0 - RADIUS, x1: o.x1 + RADIUS, z1: o.z1 + RADIUS }));
    // her seat: the right-hand cushion (the pillows are on the left); she stands with her heels at the seat's
    // front edge and the sitting clip lowers her hips back onto it, so her feet never slide
    const seatX = m.sofa.x + (m.sofa.x1 - m.sofa.x0) * 0.2;
    const near = (prefix: string, fallback: { x: number; z: number; yaw: number }) => {
      const o = m.obstacles.find((b) => b.name.startsWith(prefix));
      if (!o) return fallback;
      const cx = (o.x0 + o.x1) / 2, cz = (o.z0 + o.z1) / 2;
      const dx = 0.2 - cx, dz = 0.3 - cz, d = Math.hypot(dx, dz) || 1;   // from it toward the middle of the room
      const reach = Math.max(o.x1 - o.x0, o.z1 - o.z0) / 2 + 0.38;
      const x = cx + (dx / d) * reach, z = cz + (dz / d) * reach;
      return { x, z, yaw: Math.atan2(cx - x, cz - z) };
    };
    this.spots = {
      front: { x: m.camera.pos[0] + 0.05, z: 0.25, yaw: 0 },
      window: { x: m.window.x, z: m.window.sill_z + 0.5, yaw: Math.PI },
      sofa: { x: seatX, z: m.sofa.front_z + 0.04, yaw: 0 },
      shelf: near("wooden_display_shelves", near("Shelf", { x: 2, z: -0.7, yaw: Math.PI * 0.85 })),
      middle: { x: 0.1, z: 0.0, yaw: 0.3 },
      plant: near("potted_plant_02", { x: -1.25, z: 0.55, yaw: -1.9 }),
      away: { x: m.walls.x1 - 0.3, z: 1.6, yaw: Math.PI / 2 },   // by the right wall, out of the picture (changing clothes)
    };
    this.seat = { x: seatX, z: (m.sofa.front_z + m.sofa.back_z) / 2, y: m.sofa.seat_y };
    this.pos = { x: this.spots.front.x, z: this.spots.front.z };
    this.furniture(vrm);
    vrm.scene.rotation.y = vrm.meta?.metaVersion === "1" ? 0 : Math.PI;   // the body group turns her
    this.body.add(vrm.scene);
    vrm.scene.traverse((o) => { if ((o as THREE.Mesh).isMesh) o.castShadow = true; });
    this.apply();
  }

  /** Preload what she needs to move. */
  async ready() {
    await Promise.all(["idle", "walk", "sit_down", "sit_idle", "sit_talk", "sit_up", "lie_to_idle", "fold_arms", "idle_talk"]
      .map((n) => this.motion.load(n)));
  }

  get vrmRef() { return this.vrm; }

  /** From lying back to sitting on the sofa (talking, waking up), then `then()`. */
  sitUp(then: () => void) {
    if (this.state === "lie" || this.state === "lying_down") {
      this.lieT = this.state === "lie" ? 0 : 1 - this.lieT;
      this.state = "getting_up";
      this.motion.play("sit_idle", { fade: LIE_S * (1 - this.lieT) });
      this.then = then;
    } else if (this.state === "sit") then();
    else this.sit(then);
  }

  get busy() { return this.state !== "stand" && this.state !== "sit" && this.state !== "lie" && this.state !== "lean"; }
  get head(): THREE.Vector3 {
    return this.vrm.humanoid.getNormalizedBoneNode("head")?.getWorldPosition(new THREE.Vector3()) ?? new THREE.Vector3();
  }

  /** Walk to a place (around the furniture), then `then()`. Getting up first if she's sitting or lying. */
  goTo(place: Place, then?: () => void) {
    const go = () => {
      const s = this.spots[place];
      if (place === "sofa") {                    // round the furniture to just in front of it, then the last steps
        const before = { x: s.x, z: s.z + 0.5 };
        this.path = [...this.route(this.pos, before), { x: s.x, z: s.z }];
      } else this.path = this.route(this.pos, s);
      this.place = null;
      this.faceAt = s.yaw;
      this.then = () => { this.place = place; then?.(); };
      this.state = "walk";
      this.motion.play("walk", { fade: 0.3 });
    };
    this.getUp(go);
  }

  /** From sitting / lying / leaning back to standing, then `then()`. */
  getUp(then: () => void) {
    if (this.state === "sit") {
      this.state = "standing_up";
      this.motion.play("sit_up", { fade: 0.25 });
      this.then = then;
    } else if (this.state === "lie") {
      this.state = "getting_up";                 // back to sitting, then up like from a seat
      this.lieT = 0;
      this.motion.play("sit_idle", { fade: LIE_S });
      this.then = () => this.getUp(then);
    } else if (this.state === "lean") {
      this.state = "stand";
      then();
    } else then();
  }

  /** Sit down on the sofa (walking there first). */
  sit(then?: () => void) {
    this.goTo("sofa", () => {
      this.state = "sitting_down";
      this.motion.play("sit_down", { fade: 0.25 });
      this.then = then ?? null;
    });
  }

  /** Lie down on the sofa (head to the left arm), e.g. to sleep. */
  lieDown(then?: () => void) {
    const lie = () => {
      this.state = "lying_down";
      this.lieT = 0;
      this.motion.play("lie_to_idle", { at: 0.001, rate: 0, fade: LIE_S });   // its first frame: lying
      this.then = then ?? null;
    };
    if (this.state === "sit") lie();
    else this.sit(lie);
  }

  /** Lean on the window sill and look out. */
  leanAtWindow(then?: () => void) {
    this.goTo("window", () => {
      this.state = "lean";                       // standing at the window, looking out (her own stance)
      this.motion.stop(0.5);
      then?.();
    });
  }

  /** Turn where she stands to face a direction (0 = you), then `then()`. */
  turnTo(yaw: number, then?: () => void) {
    if (this.state === "sit" || this.state === "lie") { then?.(); return; }
    this.faceAt = yaw;
    this.state = "turn";
    this.then = then ?? null;
    if (Math.abs(angle(yaw - this.yaw)) > 0.25) this.motion.play("walk", { fade: 0.25, rate: 0.6 });   // little steps round
  }

  /** Stand still with Behaviour's own idle (talking hands, gestures). */
  standFree() {
    if (this.state === "stand" || this.state === "lean" || this.state === "turn") { this.state = "stand"; this.motion.stop(0.5); }
  }

  private route(a: Vec, b: Vec): Vec[] {
    const clear = (p: Vec, q: Vec) => !this.boxes.some((r) => hits(p, q, r));
    if (clear(a, b)) return [b];
    // visibility graph over the inflated boxes' corners
    const nodes: Vec[] = [a, b];
    for (const r of this.boxes) for (const [x, z] of [[r.x0 - 0.02, r.z0 - 0.02], [r.x1 + 0.02, r.z0 - 0.02], [r.x0 - 0.02, r.z1 + 0.02], [r.x1 + 0.02, r.z1 + 0.02]]) {
      const w = this.meta.walls;
      if (x > w.x0 + RADIUS && x < w.x1 - RADIUS && z > w.back_z + RADIUS && z < w.front_z - 1) nodes.push({ x, z });
    }
    const n = nodes.length;
    const cost = Array(n).fill(Infinity), prev = Array(n).fill(-1), done = Array(n).fill(false);
    cost[0] = 0;
    for (;;) {
      let u = -1;
      for (let i = 0; i < n; i++) if (!done[i] && (u < 0 || cost[i] < cost[u])) u = i;
      if (u < 0 || cost[u] === Infinity || u === 1) break;
      done[u] = true;
      for (let v = 0; v < n; v++) {
        if (done[v] || !clear(nodes[u], nodes[v])) continue;
        const c = cost[u] + dist(nodes[u], nodes[v]);
        if (c < cost[v]) { cost[v] = c; prev[v] = u; }
      }
    }
    if (prev[1] < 0) return [b];                           // no way round found: go straight
    const out: Vec[] = [];
    for (let i = 1; i > 0; i = prev[i]) out.unshift(nodes[i]);
    return out;
  }

  /** Where her root goes so the lying pose's hips rest on the middle of the seat, head toward the pillows. */
  private lyingSpot() {
    const h = this.motion.hipsAt("lie_to_idle", 0) ?? new THREE.Vector3(0, 0.15, 0);
    const c = Math.cos(LIE.yaw), sn = Math.sin(LIE.yaw);
    const ox = h.x * c + h.z * sn, oz = -h.x * sn + h.z * c;       // the hips' offset, turned like her body
    return { x: this.meta.sofa.x + LIE.dx - ox, z: this.seat.z + LIE.dz - oz, y: this.seat.y + LIE.dy - h.y };
  }

  private finish() {
    const t = this.then;
    this.then = null;
    t?.();
  }

  /** Long hair rests on the floor, and on the sofa seat while she's on it (without these, spring
   *  bones fall straight through: Lily's twin-tails hung under the sofa when she lay down). */
  private seatPlane: VRMSpringBoneCollider | null = null;
  private furnitureGroup: { colliders: VRMSpringBoneCollider[]; name: string } | null = null;
  private furniture(vrm: VRM) {
    const joints = (vrm.springBoneManager as unknown as { joints?: Set<{ colliderGroups: unknown[] }> } | undefined)?.joints;
    if (!joints?.size) return;
    const plane = (y: number) => {
      const c = new VRMSpringBoneCollider(new VRMSpringBoneColliderShapePlane({ offset: new THREE.Vector3(), normal: new THREE.Vector3(0, 1, 0) }));
      c.position.set(0, y, 0);
      c.updateWorldMatrix(false, false);
      return c;
    };
    this.seatPlane = plane(this.seat.y + 0.02);
    this.furnitureGroup = { colliders: [plane(0.01)], name: "furniture" };
    for (const j of joints) j.colliderGroups.push(this.furnitureGroup);
  }

  private onSofa(): boolean {
    return ["sitting_down", "sit", "standing_up", "lying_down", "lie", "getting_up"].includes(this.state);
  }

  update(dt: number) {
    if (this.furnitureGroup && this.seatPlane) {
      const cs = this.furnitureGroup.colliders, has = cs.includes(this.seatPlane);
      if (this.onSofa() && !has) cs.push(this.seatPlane);
      else if (!this.onSofa() && has) cs.splice(cs.indexOf(this.seatPlane), 1);
    }
    const m = this.motion;
    switch (this.state) {
      case "walk": {
        const target = this.path[0];
        if (!target) { this.state = "turn"; break; }
        const dx = target.x - this.pos.x, dz = target.z - this.pos.z;
        const d = Math.hypot(dx, dz);
        const want = Math.atan2(dx, dz);
        const off = angle(want - this.yaw);
        this.yaw = angle(this.yaw + THREE.MathUtils.clamp(off, -3.2 * dt, 3.2 * dt));
        // slow down for sharp turns (and to start): feet keep up with the body
        const speed = (m.speed("walk") || 0.8) * Math.max(0.15, Math.cos(Math.min(Math.abs(off), 1.4)));
        m.rate = Math.max(0.35, speed / (m.speed("walk") || 0.8));
        const step = Math.min(d, speed * dt);
        if (d > 1e-4) { this.pos.x += (dx / d) * step; this.pos.z += (dz / d) * step; }
        if (d - step < 0.02) {
          this.path.shift();
          if (!this.path.length) {
            this.state = "turn";
            const left = Math.abs(angle((this.faceAt ?? this.yaw) - this.yaw));
            if (left > 0.25) m.rate = 0.6; else { m.rate = 1; m.stop(0.35); }
          }
        }
        break;
      }
      case "turn": {
        const goal = this.faceAt ?? this.yaw;
        const off = angle(goal - this.yaw);
        this.yaw += THREE.MathUtils.clamp(off, -2.4 * dt, 2.4 * dt);
        if (Math.abs(off) < 0.03) {
          this.yaw = goal; this.state = "stand"; this.faceAt = null;
          if (m.name === "walk") { m.rate = 1; m.stop(0.3); }    // her own stance
          this.finish();
        }
        break;
      }
      case "sitting_down": {
        // back onto the seat while the clip lowers her: the hips land a little above the cushion
        // feet stay where they are; the clip lowers her hips back onto the cushion. If the seat is a bit
        // higher or lower than the clip's chair, her whole body follows a little
        const p = m.progress;
        const end = m.hipsAt("sit_down", m.length("sit_down"));
        const drop = end ? THREE.MathUtils.clamp(this.seat.y + 0.09 - end.y, -0.05, 0.08) : 0;
        this.rootY = drop * smooth(Math.min(1, p * 1.15));
        this.sitY = this.rootY;
        if (m.done) { this.state = "sit"; m.play("sit_idle", { fade: 0.3 }); this.finish(); }
        break;
      }
      case "standing_up": {
        this.rootY *= 1 - Math.min(1, dt * 3);
        if (m.done) { this.rootY = 0; this.state = "stand"; m.stop(0.4); this.finish(); }
        break;
      }
      case "lying_down":
      case "getting_up": {
        // the library's lying pose (on the floor), laid along the seat and raised onto it, blended over LIE_S
        const down = this.state === "lying_down";
        this.lieT = Math.min(1, this.lieT + dt / LIE_S);
        const lying = down ? smooth(this.lieT) : 1 - smooth(this.lieT);
        const L = this.lyingSpot();
        m.extra = LIE_BEND;                      // knees up, so she fits on the sofa
        m.extraW = lying;
        this.yaw = lerpAngle(0, LIE.yaw, lying);
        const S = this.spots.sofa;
        this.pos.x = S.x + (L.x - S.x) * lying;
        this.pos.z = S.z + (L.z - S.z) * lying;
        this.rootY = this.sitY + (L.y - this.sitY) * lying;
        if (this.lieT >= 1) {
          if (!down) m.extraW = 0;
          this.state = down ? "lie" : "sit";
          this.finish();
        }
        break;
      }
    }
    this.apply();
  }

  private apply() {
    this.body.position.set(this.pos.x, this.rootY, this.pos.z);
    this.body.rotation.y = this.yaw;
  }
}

const angle = (a: number) => Math.atan2(Math.sin(a), Math.cos(a));
const lerpAngle = (a: number, b: number, t: number) => a + angle(b - a) * t;
const smooth = (x: number) => (x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x));
