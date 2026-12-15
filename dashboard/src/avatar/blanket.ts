/**
 * A small knit blanket for sleeping on the sofa (roam mind.ts: when it's cold, rainy or winter).
 * Its shape is made from her body as she lies there: a grid over the seat, raised over her chest, hips,
 * knees and feet (capsules between those joints) and falling off toward the cushion at the edges, so it
 * drapes over her knees-up pose instead of floating as a slab. Her head and shoulders stay out.
 * It unfolds from the sofa arm as she settles and folds back up in the morning (spread 0..1).
 */
import * as THREE from "three";
import type { VRM } from "@pixiv/three-vrm";

const N = 40;                                              // grid cells along each side

function knitTexture(base: string, stripe: string): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 256;
  const x = c.getContext("2d")!;
  x.fillStyle = base;
  x.fillRect(0, 0, 256, 256);
  // rows of little V stitches, a wide stripe near each end
  for (let row = 0; row < 32; row++) {
    const y = row * 8;
    x.fillStyle = row % 16 === 2 || row % 16 === 3 ? stripe : "rgba(0,0,0,0.07)";
    for (let col = 0; col < 32; col++) {
      const cx = col * 8 + (row % 2) * 4;
      x.beginPath();
      x.moveTo(cx, y);
      x.lineTo(cx + 4, y + 7);
      x.lineTo(cx + 8, y);
      x.lineTo(cx + 4, y + 3);
      x.closePath();
      x.fill();
    }
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(3, 2);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

export class Blanket {
  readonly mesh: THREE.Mesh;
  private geo: THREE.PlaneGeometry;
  private flat: Float32Array;                              // the draped shape (spread = 1)
  private grid: Float32Array;                              // the plain unit grid it's made from
  private fold = new THREE.Vector3();                      // where it sits folded (the sofa arm)
  spread = 0;
  target = 0;

  constructor(scene: THREE.Scene, colour = "#c98f8a", stripe = "#efe3cf") {
    this.geo = new THREE.PlaneGeometry(1, 1, N, N);
    this.geo.rotateX(-Math.PI / 2);
    this.flat = new Float32Array(this.geo.attributes.position.array);
    this.grid = this.flat.slice();
    this.mesh = new THREE.Mesh(this.geo, new THREE.MeshStandardMaterial({
      map: knitTexture(colour, stripe), roughness: 0.95, side: THREE.DoubleSide,
    }));
    this.mesh.castShadow = this.mesh.receiveShadow = true;
    this.mesh.visible = false;
    scene.add(this.mesh);
  }

  /** Shape it over her as she lies now (call once she's lying), resting on a seat at height `seatY`. */
  drape(vrm: VRM, seatY: number, armX: number) {
    vrm.scene.updateMatrixWorld(true);
    const h = vrm.humanoid;
    // the drawn bones (the page mirrors the normalized ones for a VRM 1.0 model while it poses her)
    const at = (b: string) => (h.getRawBoneNode(b as never) ?? h.getNormalizedBoneNode(b as never))?.getWorldPosition(new THREE.Vector3()) ?? new THREE.Vector3();
    const hasUpper = !!(h.getRawBoneNode("upperChest" as never) ?? h.getNormalizedBoneNode("upperChest" as never));
    const chest = at(hasUpper ? "upperChest" : "chest"), hips = at("hips");   // upperChest is optional in VRM
    const kneeL = at("leftLowerLeg"), kneeR = at("rightLowerLeg"), footL = at("leftFoot"), footR = at("rightFoot");
    // capsules [a, b, radius]: the body under the blanket, from just below the shoulders to the feet
    const shoulder = chest.clone().lerp(hips, 0.15);
    const caps: [THREE.Vector3, THREE.Vector3, number][] = [
      [shoulder, hips, 0.13], [hips, kneeL, 0.085], [hips, kneeR, 0.085], [kneeL, footL, 0.06], [kneeR, footR, 0.06],
    ];
    const pts = [shoulder, hips, kneeL, kneeR, footL, footR];
    const lo = new THREE.Vector3(Infinity, 0, Infinity), hi = new THREE.Vector3(-Infinity, 0, -Infinity);
    for (const p of pts) { lo.min(p); hi.max(p); }
    const pad = 0.2;
    const x0 = lo.x - pad * 0.4, x1 = hi.x + pad, z0 = lo.z - pad, z1 = hi.z + pad * 1.4;    // hangs over the front edge
    const pos = this.geo.attributes.position as THREE.BufferAttribute;
    const seg = new THREE.Vector3(), q = new THREE.Vector3();
    for (let i = 0; i < pos.count; i++) {
      const u = this.grid[i * 3] + 0.5, v = this.grid[i * 3 + 2] + 0.5;
      const x = x0 + (x1 - x0) * u, z = z0 + (z1 - z0) * v;
      let y = seatY + 0.015;
      for (const [a, b, r] of caps) {
        // highest point of the capsule's top above (x, z)
        seg.subVectors(b, a);
        const len2 = seg.lengthSq() || 1;
        q.set(x, 0, z);
        const t = Math.max(0, Math.min(1, ((q.x - a.x) * seg.x + (q.z - a.z) * seg.z) / (seg.x * seg.x + seg.z * seg.z || len2)));
        const cx = a.x + seg.x * t, cy = a.y + seg.y * t, cz = a.z + seg.z * t;
        const d = Math.hypot(x - cx, z - cz);
        const reach = r + 0.07;                           // cloth spans a little past the body before it falls
        if (d < reach) y = Math.max(y, cy + Math.sqrt(Math.max(0, reach * reach - d * d)) * (r / reach) + 0.02);
        else if (d < reach + 0.16) y = Math.max(y, cy + r * 0.6 - (d - reach) * 1.6);
      }
      // the part past the seat's front edge hangs down
      if (v > 0.86) y = Math.max(seatY - 0.12, y - (v - 0.86) * 1.2);
      pos.setXYZ(i, x, y, z);
    }
    // soften: cloth doesn't hold sharp ledges (a few passes of neighbour averaging, never sinking into her)
    const W = N + 1, ys = new Float32Array(pos.count);
    for (let i = 0; i < pos.count; i++) ys[i] = pos.getY(i);
    const floor = ys.slice();
    for (let pass = 0; pass < 6; pass++) {
      const nx = ys.slice();
      for (let r = 1; r < N; r++) for (let c = 1; c < N; c++) {
        const i = r * W + c;
        nx[i] = Math.max(floor[i] - 0.015, (ys[i] * 2 + ys[i - 1] + ys[i + 1] + ys[i - W] + ys[i + W]) / 6);
      }
      ys.set(nx);
    }
    for (let i = 0; i < pos.count; i++) pos.setY(i, ys[i]);
    pos.needsUpdate = true;
    this.geo.computeVertexNormals();
    this.flat = new Float32Array(pos.array);
    this.fold.set(armX, seatY + 0.06, (z0 + z1) / 2);
  }

  update(dt: number) {
    const k = 1 - Math.exp(-dt * 2.2);
    this.spread += (this.target - this.spread) * k;
    if (Math.abs(this.target - this.spread) < 0.002) this.spread = this.target;
    this.mesh.visible = this.spread > 0.02;
    if (!this.mesh.visible) return;
    // folding: shrink toward the sofa arm (a neat folded square), unfolding the other way
    const s = this.spread;
    const pos = this.geo.attributes.position as THREE.BufferAttribute;
    for (let i = 0; i < pos.count; i++) {
      const x = this.flat[i * 3], y = this.flat[i * 3 + 1], z = this.flat[i * 3 + 2];
      pos.setXYZ(i, this.fold.x + (x - this.fold.x) * s, this.fold.y + (y - this.fold.y) * s, this.fold.z + (z - this.fold.z) * Math.max(s, 0.35));
    }
    pos.needsUpdate = true;
    if (s < 1) this.geo.computeVertexNormals();
  }
}
