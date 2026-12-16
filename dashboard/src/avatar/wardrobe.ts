/**
 * Her wardrobe (her own screen): a hanger button in the corner opens a panel with every hairstyle and
 * outfit in her model as picture cards; tap one and she wears it at once (and keeps it: the window
 * saves the pick in data/avatar-look.json). New styles and outfits show up here by themselves:
 *   hair:    "long" (her VRoid hair) + every mesh "Hairstyle_<name>"
 *   outfits: "varsity" (the jacket and skirt she was built with) + every mesh "Outfit_<name>"
 * Pictures come from wardrobe/<kind>_<name>.png (scripts/wardrobe_thumbs.py); a letter tile if missing.
 */
import type { VRM } from "@pixiv/three-vrm";
import type * as THREE from "three";
import "./wardrobe.css";

export type Kind = "hair" | "outfit" | "extra";
export const KINDS: Kind[] = ["hair", "outfit", "extra"];
const DEFAULT: Record<Kind, string> = { hair: "long", outfit: "varsity", extra: "none" };
const PREFIX: Record<Kind, string> = { hair: "Hairstyle_", outfit: "Outfit_", extra: "Extra_" };
const HEADING: Record<Kind, string> = { hair: "Hair", outfit: "Outfits", extra: "Extras" };
const LABEL: Record<string, string> = {
  "hair:long": "Long (anime)", "hair:smooth": "Smooth", "hair:half_up": "Half-up", "hair:bun": "Messy bun",
  "hair:bob_braid": "Bob + braid", "hair:ponytail": "High ponytail", "hair:long_ponytail": "Long ponytail",
  "outfit:varsity": "Her own", "outfit:snow_hoodie": "Snow hoodie", "outfit:grey_dress": "Grey dress",
  "outfit:mint_blouse": "Mint blouse", "outfit:red_dress": "Red winter dress", "outfit:biker_jacket": "Biker jacket",
  "outfit:cream_cargo": "Knit + cargo", "outfit:black_dress": "Black dress", "outfit:denim_tie": "Denim + white skirt",
  "outfit:blouse_navy": "Blouse + navy dress", "outfit:autumn_trench": "Autumn trench", "outfit:white_dress": "White dress",
  "outfit:hoodie_skirt": "Hoodie + skirt", "outfit:knit_shorts": "Knit + shorts",
  "outfit:vampire": "Vampire coat", "outfit:witch_dress": "Witch dress", "outfit:space_suit": "Space suit",
  "outfit:fantasy_coat": "Fantasy coat", "outfit:rose_dress": "Rose dress", "outfit:tactical": "Tactical jacket",
  "hair:side_swept": "Long side-swept", "hair:side_ponytail": "Side ponytail", "hair:bob": "Bob + bun",
  "extra:none": "None", "extra:catears": "Cat ears", "extra:wolf": "Wolf ears + tail", "extra:witch_hat": "Witch hat",
};
// the clothes she was built with (outfit "varsity"): parts of her body mesh, by material
// (Sanae's jacket and skirt; Lily's blouse, dress, stockings, boots and her hat/glasses toggles)
const BUILT_IN = /^Sanae_(Jacket|Skirt)|^(clothes0\d[A-Z]?|pantyhose|FBI|hat01|glasses)_mtoon$/;
// her own hair by material, for models whose hair isn't a mesh of its own (Lily's hair0N_mtoon)
const OWN_HAIR = /^hair0\d_mtoon$/;

const nice = (kind: Kind, name: string) =>
  LABEL[`${kind}:${name}`] ?? name.replace(/[_-]+/g, " ").replace(/^\w/, (c) => c.toUpperCase());

/** What she can wear, from the model. */
export function closet(v: VRM): Record<Kind, string[]> {
  const out: Record<Kind, Set<string>> = { hair: new Set([DEFAULT.hair]), outfit: new Set([DEFAULT.outfit]), extra: new Set([DEFAULT.extra]) };
  v.scene.traverse((o) => {
    for (const kind of KINDS) {
      if (o.name.startsWith(PREFIX[kind])) out[kind].add(o.name.slice(PREFIX[kind].length));
    }
  });
  return { hair: [...out.hair], outfit: [...out.outfit], extra: [...out.extra] };
}

/** Her own body mesh (skin + the clothes she was built with): borrowed outfits bring their own skin. */
const inBody = (o: THREE.Object3D) => {
  for (let p: THREE.Object3D | null = o; p; p = p.parent) if (/^Body/.test(p.name)) return true;
  return false;
};

const materialName = (o: THREE.Object3D) => {
  const m = (o as THREE.Mesh).material as THREE.Material | THREE.Material[] | undefined;
  return (Array.isArray(m) ? m[0] : m)?.name ?? "";
};

/** Show one style of a kind, hide the rest. Unknown names fall back to the default. Returns the one worn. */
export function wear(v: VRM, kind: Kind, name: string): string {
  const pick = closet(v)[kind].includes(name) ? name : DEFAULT[kind];
  let lift = 1;     // a fuller style carries how much her headphones grow to sit on its hair (node extras)
  if (kind === "hair") v.scene.traverse((o) => { if (o.name === PREFIX.hair + pick) lift = Number(o.userData?.phones) || 1; });
  // outfits borrowed from other VRoid models carry their own body skin: hers hides with her clothes
  const own = kind === "outfit" && v.meta?.metaVersion === "1";
  let grown = false;  // only the outermost "Headphones" object (its primitives' meshes may share the name)
  v.scene.traverse((o) => {
    if (kind === "hair" && o.name === "Headphones" && !grown) { o.scale.setScalar(lift); grown = true; }
    if (o.name.startsWith(PREFIX[kind])) o.visible = o.name === PREFIX[kind] + pick;
    else if (kind === "hair" && (o.name.startsWith("Hair001") || o.name === "Hair" || ((o as THREE.Mesh).isMesh && OWN_HAIR.test(materialName(o))))) o.visible = pick === DEFAULT.hair;   // her own hair
    else if (kind === "outfit" && (o as THREE.Mesh).isMesh && (BUILT_IN.test(materialName(o)) || (own && inBody(o)))) o.visible = pick === DEFAULT.outfit;
  });
  return pick;
}

const HANGER = `<svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="currentColor" stroke-width="1.7"
  stroke-linecap="round" stroke-linejoin="round"><path d="M12 7.5a2 2 0 1 1 2-2"/><path d="M12 7.5v1.2L3.2 15.1a1.3 1.3 0 0 0 .8 2.4h16a1.3 1.3 0 0 0 .8-2.4L12 8.7"/></svg>`;

export class Wardrobe {
  private btn: HTMLButtonElement;
  private panel: HTMLDivElement;
  private worn: Record<Kind, string>;

  constructor(private vrm: VRM, worn: Record<Kind, string>, private save: (kind: Kind, name: string) => void) {
    this.worn = { ...worn };
    this.btn = document.createElement("button");
    this.btn.id = "wardrobe-btn";
    this.btn.title = "Wardrobe";
    this.btn.innerHTML = HANGER;
    this.btn.addEventListener("click", () => this.toggle());
    this.panel = document.createElement("div");
    this.panel.id = "wardrobe";
    document.body.append(this.btn, this.panel);
  }

  get open() { return this.panel.classList.contains("on"); }

  toggle(show = !this.open) {
    if (show) this.draw();
    this.panel.classList.toggle("on", show);
    this.btn.classList.toggle("on", show);
  }

  private draw() {
    const have = closet(this.vrm);
    this.panel.innerHTML = `<div class="head"><span>Wardrobe</span><button class="close" aria-label="Close">×</button></div>`;
    this.panel.querySelector(".close")!.addEventListener("click", () => this.toggle(false));
    for (const kind of KINDS) {
      if (have[kind].length < 2) continue;             // nothing to choose
      const sec = document.createElement("section");
      sec.innerHTML = `<h3>${HEADING[kind]}</h3>`;
      const grid = document.createElement("div");
      grid.className = "grid";
      for (const name of have[kind]) {
        const card = document.createElement("button");
        card.className = "card" + (this.worn[kind] === name ? " worn" : "");
        const label = nice(kind, name);
        card.innerHTML = `<div class="pic"><img alt="" src="wardrobe/${kind}_${encodeURIComponent(name)}.png">
          <span class="letter">${label[0]}</span></div><span class="name">${label}</span>`;
        const img = card.querySelector("img")!;
        img.addEventListener("load", () => card.classList.add("has-pic"));
        card.addEventListener("click", () => {
          this.worn[kind] = wear(this.vrm, kind, name);
          this.save(kind, this.worn[kind]);
          this.draw();
        });
        grid.appendChild(card);
      }
      sec.appendChild(grid);
      this.panel.appendChild(sec);
    }
  }
}
