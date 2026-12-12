/**
 * Her "3D" look: the VRoid toon (MToon) materials swapped for physically based ones with the same
 * textures, so light wraps around her (soft shading, highlights on hair, satin on the jacket) instead of
 * flat colour with a hard shadow line. The toon outlines go. An environment light (a soft room) fills her
 * from all sides; the room's key light gives her shape and soft self-shadows.
 * Her face stays hers: eyes, brows, lashes and mouth keep their drawn colours (lit, but not glossy).
 */
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";

type Kind = "skin" | "hair" | "eye" | "face" | "satin" | "cloth" | "highlight";

/** What a VRoid material is, from its name (VRoid names: Body_00_SKIN, HairBack_00_HAIR, EyeIris_00_EYE...). */
export function kindOf(name: string): Kind {
  const n = name.toUpperCase();
  if (/HIGHLIGHT/.test(n)) return "highlight";
  if (/EYE(IRIS|WHITE)|_EYE\b|IRIS/.test(n)) return "eye";
  if (/BROW|LASH|EYELINE|MOUTH|FACE_?00_?(MTH|BRW|EYE)/.test(n)) return "face";
  if (/HAIR/.test(n)) return "hair";
  if (/SKIN|FACE|BODY/.test(n)) return "skin";
  if (/TOPS|JACKET|OUTER/.test(n)) return "satin";
  return "cloth";
}

// spec = how much a surface reflects head-on (skin and cloth little; white sheen greyed her out at first)
const LOOK: Record<Kind, { rough: number; spec: number; sheen?: number; clearcoat?: number; env: number }> = {
  skin: { rough: 0.72, spec: 0.12, sheen: 0.2, env: 0.6 },
  hair: { rough: 0.42, spec: 0.5, env: 0.8 },
  eye: { rough: 0.2, spec: 0.5, clearcoat: 0.6, env: 0.5 },
  face: { rough: 0.95, spec: 0.1, env: 0.4 },
  satin: { rough: 0.45, spec: 0.55, env: 0.8 },
  cloth: { rough: 0.85, spec: 0.25, sheen: 0.2, env: 0.7 },
  highlight: { rough: 1, spec: 0, env: 0 },
};

type Toon = THREE.Material & {
  isMToonMaterial?: boolean; isOutline?: boolean; map?: THREE.Texture | null; color?: THREE.Color;
  normalMap?: THREE.Texture | null; emissive?: THREE.Color; emissiveMap?: THREE.Texture | null;
  shadeColorFactor?: THREE.Color;
};

function convert(m: Toon): THREE.Material {
  if (m.isOutline) {
    const gone = new THREE.MeshBasicMaterial({ visible: false });
    return gone;
  }
  const kind = kindOf(m.name);
  if (kind === "highlight") {
    return new THREE.MeshBasicMaterial({ map: m.map ?? null, color: m.color, transparent: true,
      alphaTest: (m as { alphaTest?: number }).alphaTest ?? 0, side: m.side, depthWrite: m.depthWrite });
  }
  const look = LOOK[kind];
  const p = new THREE.MeshPhysicalMaterial({
    name: m.name, map: m.map ?? null, color: m.color?.clone() ?? new THREE.Color(1, 1, 1),
    normalMap: m.normalMap ?? null, roughness: look.rough, metalness: 0,
    specularIntensity: look.spec,
    sheen: look.sheen ?? 0, sheenRoughness: 0.7, sheenColor: (m.color?.clone() ?? new THREE.Color(1, 1, 1)).multiplyScalar(0.6),
    clearcoat: look.clearcoat ?? 0, clearcoatRoughness: 0.1, envMapIntensity: look.env,
    emissive: m.emissive?.clone() ?? new THREE.Color(0, 0, 0), emissiveMap: m.emissiveMap ?? null,
    transparent: m.transparent, alphaTest: (m as { alphaTest?: number }).alphaTest ?? 0, opacity: m.opacity,
    side: m.side, depthWrite: m.depthWrite,
  });
  if (kind === "skin") {
    // lit like real skin, the toon texture came out pale yellow: pinker base, a little warm glow from
    // inside (stands in for light scattering under skin), so her cheeks keep their blush
    p.color.multiply(new THREE.Color(1.0, 0.9, 0.9));
    p.emissive = new THREE.Color(0.11, 0.045, 0.04);
    p.emissiveMap = m.map ?? null;
    p.sheenColor = new THREE.Color(1, 0.55, 0.5).multiplyScalar(0.5);
  }
  return p;
}

/** Her face keeps its toon shading (?face=3d to try it lit too): anime faces are drawn for it, and lit
 * like a real one it went flat and yellow, and lost the blush. Its outline goes, like the rest. */
const FACE_3D = new URLSearchParams(location.search).get("face") === "3d";
function keep(m: THREE.Material): boolean {
  if (FACE_3D || (m as Toon).isOutline) return false;
  const face = /FACE|EYE/i.test(m.name) && (m as Toon).isMToonMaterial === true;
  if (face) m.toneMapped = false;                   // as drawn: the filmic curve made the toon face dull grey
  return face;
}

/** Swap her materials, give the scene a soft environment and the renderer filmic tone and shadows. */
export function makeLifelike(root: THREE.Object3D, renderer: THREE.WebGLRenderer, scene: THREE.Scene,
                             key: THREE.DirectionalLight) {
  const seen = new Map<THREE.Material, THREE.Material>();
  const swap = (m: THREE.Material) => {
    if (!seen.has(m)) seen.set(m, keep(m) ? m : (m as Toon).isMToonMaterial || (m as Toon).isOutline ? convert(m as Toon) : m);
    return seen.get(m)!;
  };
  root.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (!mesh.isMesh) return;
    mesh.material = Array.isArray(mesh.material) ? mesh.material.map(swap) : swap(mesh.material);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
  });
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environmentIntensity = 0.3;
  renderer.toneMapping = THREE.NeutralToneMapping;      // keeps her colours (AgX greyed them)
  renderer.toneMappingExposure = 1.0;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024);
  key.shadow.bias = -0.0004;
  key.shadow.normalBias = 0.02;
  key.shadow.radius = 4;
  const cam = key.shadow.camera;
  cam.left = -0.6; cam.right = 0.6; cam.top = 2.0; cam.bottom = 0.6; cam.near = 0.1; cam.far = 6;
  cam.updateProjectionMatrix();
  key.target.position.set(0, 1.3, 0);
  scene.add(key.target);
  return [...new Set(seen.keys())].map((m) => `${m.name}:${kindOf(m.name)}`);
}
