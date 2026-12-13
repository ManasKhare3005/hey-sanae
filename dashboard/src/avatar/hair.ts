/**
 * Her hair's air: the spring bones' gravity drifts a little over time (slow, overlapping waves), so when
 * she's still her hair still breathes and sways a touch instead of hanging frozen. The model file gives
 * the springs their softness and length (sanae/avatar/refine.py); this only nudges the pull's direction.
 */
import * as THREE from "three";
import type { VRM } from "@pixiv/three-vrm";

type Joint = { bone: THREE.Object3D; settings: { gravityDir: THREE.Vector3; gravityPower: number } };

export class HairAir {
  private joints: { j: Joint; dir: THREE.Vector3; power: number; phase: number }[] = [];

  constructor(vrm: VRM, private strength = 0.06) {
    const manager = vrm.springBoneManager as unknown as { joints: Set<Joint> } | undefined;
    for (const j of manager?.joints ?? []) {
      if (!/^HairJoint/.test(j.bone.name)) continue;
      // locks lower down a chain move a bit later than the ones above (the phase), like real hair
      const depth = (j.bone.name.match(/_ext(\d)/)?.[1] ?? "0");
      this.joints.push({ j, dir: j.settings.gravityDir.clone(), power: j.settings.gravityPower,
                         phase: Number(depth) * 0.35 + Math.random() * 0.3 });
    }
  }

  get count() { return this.joints.length; }

  update(seconds: number) {
    for (const { j, dir, power, phase } of this.joints) {
      const t = seconds + phase;
      const x = 0.6 * Math.sin(t * 0.83) + 0.4 * Math.sin(t * 1.91 + 1.3);
      const z = 0.6 * Math.sin(t * 0.61 + 2.1) + 0.4 * Math.sin(t * 1.37);
      j.settings.gravityDir.set(dir.x + x * this.strength, dir.y, dir.z + z * this.strength).normalize();
      j.settings.gravityPower = power * (1 + 0.15 * Math.sin(t * 0.5));
    }
  }
}
