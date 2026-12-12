/**
 * Her room on her own screen: a wall, a window with the real sky outside (sun position for where she
 * lives: dawn, day, sunset, night with stars and the moon), and furniture from data/room.json.
 * Everything is built from simple shapes here, so adding a thing = one line in that file.
 * x in the file = metres toward the laptop side; `toward` (+1 / -1) mirrors it.
 */
import * as THREE from "three";

export type RoomItem = { type: string; x: number; y?: number; z?: number; color?: string; scale?: number; flip?: boolean };
export type RoomSpec = { wall: string; floor: string; items: RoomItem[]; latitude: number; longitude: number };

const WALL_Z = -1.45;

/** Sun elevation in degrees at a time and place (good to a degree or so; enough for a sky). */
export function sunElevation(date: Date, lat: number, lon: number): number {
  const rad = Math.PI / 180;
  const start = Date.UTC(date.getUTCFullYear(), 0, 0);
  const day = (date.getTime() - start) / 86_400_000;
  const g = (2 * Math.PI / 365) * (day - 1);
  const decl = 0.006918 - 0.399912 * Math.cos(g) + 0.070257 * Math.sin(g) - 0.006758 * Math.cos(2 * g)
    + 0.000907 * Math.sin(2 * g) - 0.002697 * Math.cos(3 * g) + 0.00148 * Math.sin(3 * g);
  const eqt = 229.18 * (0.000075 + 0.001868 * Math.cos(g) - 0.032077 * Math.sin(g) - 0.014615 * Math.cos(2 * g)
    - 0.040849 * Math.sin(2 * g));
  const minutes = date.getUTCHours() * 60 + date.getUTCMinutes() + eqt + 4 * lon;
  const ha = (minutes / 4 - 180) * rad;
  const s = Math.sin(lat * rad) * Math.sin(decl) + Math.cos(lat * rad) * Math.cos(decl) * Math.cos(ha);
  return Math.asin(Math.max(-1, Math.min(1, s))) / rad;
}

/** Moon phase 0..1 (0 = new, 0.5 = full). */
export function moonPhase(date: Date): number {
  const days = (date.getTime() - Date.UTC(2000, 0, 6, 18, 14)) / 86_400_000;
  return ((days % 29.530588) + 29.530588) % 29.530588 / 29.530588;
}

const mix = (a: string, b: string, t: number) => new THREE.Color(a).lerp(new THREE.Color(b), Math.max(0, Math.min(1, t)));

/** Sky colours (top, horizon) for a sun elevation. */
function skyColours(elev: number): [THREE.Color, THREE.Color] {
  if (elev < -10) return [new THREE.Color("#060a1c"), new THREE.Color("#16203f")];
  if (elev < -2) { const t = (elev + 10) / 8; return [mix("#060a1c", "#2a2f6a", t), mix("#16203f", "#c0677a", t)]; }
  if (elev < 8) { const t = (elev + 2) / 10; return [mix("#2a2f6a", "#4f8fd8", t), mix("#c0677a", "#f6c08a", t)]; }
  const t = Math.min(1, (elev - 8) / 20);
  return [mix("#4f8fd8", "#3f8ee8", t), mix("#f6c08a", "#cfe7f7", t)];
}

/** The sky (and the desert outside) on a 2D canvas: the window's view, drawn for a time and sun height. */
export function paintSky(c: HTMLCanvasElement, now: Date, elev: number, stars: [number, number, number][]) {
  const x = c.getContext("2d")!;
  const [top, horizon] = skyColours(elev);
  const g = x.createLinearGradient(0, 0, 0, c.height);
  g.addColorStop(0, `#${top.getHexString()}`);
  g.addColorStop(0.78, `#${horizon.getHexString()}`);
  x.fillStyle = g;
  x.fillRect(0, 0, c.width, c.height);
  if (elev < -4) {                                                      // stars, fading in with the dark
    const a = Math.min(1, (-4 - elev) / 8);
    for (const [sx, sy, r] of stars) {
      x.fillStyle = `rgba(255,255,240,${a * (0.5 + 0.5 * Math.sin(sx * 999))})`;
      x.fillRect(sx * c.width, sy * c.height, r * 1.6, r * 1.6);
    }
    const ph = moonPhase(now);                                          // the moon, lit by its phase
    const mx = c.width * 0.7, my = c.height * 0.22, mr = 16;
    x.fillStyle = `rgba(250,246,226,${a})`;
    x.beginPath(); x.arc(mx, my, mr, 0, Math.PI * 2); x.fill();
    // shadow disc: covers it at new moon, slides off to one side by full (waxing = lit on the right)
    const off = (ph < 0.5 ? -1 : 1) * 2.1 * mr * Math.sin(Math.PI * ph);
    x.fillStyle = `#${top.getHexString()}`;
    x.beginPath(); x.arc(mx + off, my, mr + 0.5, 0, Math.PI * 2); x.fill();
  } else {                                                              // the sun, low near sunrise / sunset
    const sy = c.height * (0.78 - Math.min(0.65, Math.max(-0.1, elev / 50)));
    const glow = x.createRadialGradient(c.width * 0.35, sy, 4, c.width * 0.35, sy, 70);
    glow.addColorStop(0, "rgba(255,244,214,0.95)");
    glow.addColorStop(0.25, "rgba(255,226,170,0.55)");
    glow.addColorStop(1, "rgba(255,226,170,0)");
    x.fillStyle = glow;
    x.fillRect(0, 0, c.width, c.height);
  }
  // the desert outside: far mountains, then near hills with a couple of saguaros
  const night = Math.max(0, Math.min(1, (2 - elev) / 10));
  const far = new THREE.Color("#9c7f86").lerp(new THREE.Color("#252038"), night);
  const near = new THREE.Color("#b58a63").lerp(new THREE.Color("#1a1626"), night);
  x.fillStyle = `#${far.getHexString()}`;
  x.beginPath(); x.moveTo(0, c.height);
  for (let i = 0; i <= 12; i++) x.lineTo((c.width / 12) * i, c.height * (0.66 + 0.06 * Math.sin(i * 1.3) + 0.03 * Math.sin(i * 3.1)));
  x.lineTo(c.width, c.height); x.fill();
  x.fillStyle = `#${near.getHexString()}`;
  x.beginPath(); x.moveTo(0, c.height);
  for (let i = 0; i <= 8; i++) x.lineTo((c.width / 8) * i, c.height * (0.8 + 0.035 * Math.sin(i * 2.1)));
  x.lineTo(c.width, c.height); x.fill();
  for (const [cx, hgt] of [[0.22, 0.2], [0.8, 0.14]] as const) {
    const bx = c.width * cx, by = c.height * 0.83, hh = c.height * hgt, w = 9;
    x.fillRect(bx - w / 2, by - hh, w, hh);
    x.fillRect(bx - 22, by - hh * 0.55, 18, 7); x.fillRect(bx - 22, by - hh * 0.8, 7, hh * 0.3);
    x.fillRect(bx + 4, by - hh * 0.4, 16, 7); x.fillRect(bx + 13, by - hh * 0.68, 7, hh * 0.3);
  }
}

export class Room {
  readonly group = new THREE.Group();
  private sky: THREE.CanvasTexture;
  private skyCanvas = document.createElement("canvas");
  private tinted: { m: THREE.MeshStandardMaterial; base: THREE.Color }[] = [];
  private glows: { m: THREE.MeshStandardMaterial; colour: THREE.Color; strength: number }[] = [];
  private clockHands: { h: THREE.Object3D; m: THREE.Object3D }[] = [];
  private lamp = new THREE.PointLight(0xffb36b, 0, 4, 1.6);
  private stars: [number, number, number][] = [];

  constructor(private spec: RoomSpec, private toward: number) {
    for (let i = 0; i < 90; i++) this.stars.push([Math.random(), Math.random() * 0.75, 0.4 + Math.random() * 0.8]);
    this.skyCanvas.width = 512;
    this.skyCanvas.height = 384;
    this.sky = new THREE.CanvasTexture(this.skyCanvas);
    this.sky.colorSpace = THREE.SRGBColorSpace;
    this.build();
    this.update(new Date());
  }

  // ----- materials -----
  private mat(colour: string, rough = 0.9): THREE.MeshStandardMaterial {
    const m = new THREE.MeshStandardMaterial({ color: colour, roughness: rough, metalness: 0 });
    this.tinted.push({ m, base: new THREE.Color(colour) });
    return m;
  }
  private glow(colour: string, strength = 1): THREE.MeshStandardMaterial {
    const m = this.mat(colour, 0.6);
    this.glows.push({ m, colour: new THREE.Color(colour), strength });
    return m;
  }
  private box(w: number, h: number, d: number, m: THREE.Material, x: number, y: number, z: number, parent: THREE.Object3D = this.group) {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m);
    mesh.position.set(x, y, z);
    parent.add(mesh);
    return mesh;
  }

  // ----- the room -----
  private build() {
    const g = this.group;
    const wall = this.mat(this.spec.wall);
    const win = this.spec.items.find((i) => i.type === "window");
    const wx = win ? this.toward * win.x : 99, wy = win?.y ?? 1.35, ww = 0.95 * (win?.scale ?? 1), wh = 0.85 * (win?.scale ?? 1);
    // the wall, with a hole where the window is
    const L = -4, R = 4, T = 3.2;
    const piece = (x0: number, x1: number, y0: number, y1: number) => {
      if (x1 > x0 && y1 > y0) this.box(x1 - x0, y1 - y0, 0.06, wall, (x0 + x1) / 2, (y0 + y1) / 2, WALL_Z);
    };
    piece(L, wx - ww / 2, 0, T);
    piece(wx + ww / 2, R, 0, T);
    piece(wx - ww / 2, wx + ww / 2, 0, wy - wh / 2);
    piece(wx - ww / 2, wx + ww / 2, wy + wh / 2, T);
    // skirting board and floor
    this.box(R - L, 0.08, 0.02, this.mat("#efe6da"), 0, 0.04, WALL_Z + 0.04);
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(R - L, 4), this.mat(this.spec.floor, 0.7));
    floor.rotation.x = -Math.PI / 2;
    floor.position.set(0, 0, WALL_Z + 2);
    g.add(floor);
    // the sky outside (unlit: it is the light)
    const sky = new THREE.Mesh(new THREE.PlaneGeometry(ww * 2.4, wh * 2.2), new THREE.MeshBasicMaterial({ map: this.sky }));
    sky.position.set(win ? wx : 99, wy, WALL_Z - 0.45);
    g.add(sky);
    this.lamp.position.set(0, 1.5, WALL_Z + 0.4);
    g.add(this.lamp);
    for (const item of this.spec.items) {
      const x = this.toward * item.x;
      const s = item.scale ?? 1;
      const holder = new THREE.Group();
      holder.position.set(x, 0, 0);
      holder.scale.setScalar(s);
      if (item.flip) holder.scale.x *= -1;
      const at = (fallback: number) => (item.y ?? fallback) / s;
      switch (item.type) {
        case "window": this.window(ww, wh, wy, wx); break;
        case "sofa": this.sofa(holder, item.color ?? "#6f7f99", item.z); break;
        case "lamp": this.floorLamp(holder, item.z); this.lamp.position.x = x; break;
        case "plant": this.plant(holder, item.z); break;
        case "shelf": this.shelf(holder, at(1.55)); break;
        case "poster": this.poster(holder, at(1.45), item.color ?? "#e8a0a8"); break;
        case "frame": this.frame(holder, at(1.5), item.color ?? "#9fc5e8"); break;
        case "clock": this.clock(holder, at(1.75)); break;
        case "string_lights": this.stringLights(holder, at(1.95)); break;
        case "rug": this.rug(holder, item.color ?? "#c98f7a", item.z); break;
        case "beanbag": this.beanbag(holder, item.color ?? "#d98c5f", item.z); break;
        case "desk": this.desk(holder, item.z); break;
      }
      if (item.type !== "window") g.add(holder);
    }
  }

  private window(w: number, h: number, y: number, x: number) {
    const white = this.mat("#f4f1ea", 0.6);
    const t = 0.05;
    this.box(w + 2 * t, t, 0.1, white, x, y + h / 2 + t / 2, WALL_Z);
    this.box(w + 2 * t, t, 0.1, white, x, y - h / 2 - t / 2, WALL_Z);
    this.box(t, h, 0.1, white, x - w / 2 - t / 2, y, WALL_Z);
    this.box(t, h, 0.1, white, x + w / 2 + t / 2, y, WALL_Z);
    this.box(0.025, h, 0.04, white, x, y, WALL_Z);                       // the cross bars
    this.box(w, 0.025, 0.04, white, x, y + h * 0.12, WALL_Z);
    this.box(w + 0.2, 0.035, 0.16, white, x, y - h / 2 - 0.06, WALL_Z + 0.07);   // sill
    const curtain = this.mat("#e9d2c4", 1);
    for (const side of [-1, 1]) {
      const c = this.box(0.22, h + 0.45, 0.05, curtain, x + side * (w / 2 + 0.14), y - 0.12, WALL_Z + 0.09);
      c.scale.z = 1;
    }
    this.box(w + 0.75, 0.025, 0.025, this.mat("#8a7560"), x, y + h / 2 + 0.16, WALL_Z + 0.12);   // curtain rail
  }

  private sofa(p: THREE.Group, colour: string, z = -1.05) {
    const m = this.mat(colour), cushion = this.mat(new THREE.Color(colour).offsetHSL(0, 0, 0.06).getStyle());
    this.box(1.7, 0.36, 0.78, m, 0, 0.2, z, p);
    this.box(1.7, 0.55, 0.2, m, 0, 0.62, z - 0.3, p);
    for (const s of [-1, 1]) this.box(0.18, 0.55, 0.78, m, s * 0.85, 0.38, z, p);
    for (const s of [-0.38, 0.38]) this.box(0.72, 0.12, 0.6, cushion, s, 0.43, z + 0.05, p);
    const pillow = this.mat("#f0c6a8");
    const pl = this.box(0.34, 0.3, 0.1, pillow, -0.55, 0.62, z - 0.14, p);
    pl.rotation.z = 0.12;
  }

  private floorLamp(p: THREE.Group, z = -1.15) {
    const metal = this.mat("#3b3634", 0.5);
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.015, 0.015, 1.45, 8), metal);
    pole.position.set(0, 0.73, z);
    p.add(pole);
    const base = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.16, 0.03, 20), metal);
    base.position.set(0, 0.015, z);
    p.add(base);
    const shade = new THREE.Mesh(new THREE.CylinderGeometry(0.13, 0.21, 0.26, 24, 1, true), this.glow("#f3dfc0", 1.1));
    (shade.material as THREE.Material).side = THREE.DoubleSide;
    shade.position.set(0, 1.5, z);
    p.add(shade);
  }

  private plant(p: THREE.Group, z = -1.2) {
    const pot = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.12, 0.32, 16), this.mat("#c4774f"));
    pot.position.set(0, 0.16, z);
    p.add(pot);
    const leaf = this.mat("#4f7d4a"), leaf2 = this.mat("#6a9a5c");
    for (let i = 0; i < 11; i++) {
      const a = (i / 11) * Math.PI * 2, tall = 0.45 + (i % 3) * 0.17;
      const l = new THREE.Mesh(new THREE.SphereGeometry(0.11, 8, 6), i % 2 ? leaf : leaf2);
      l.scale.set(0.55, 1.9, 0.35);
      l.position.set(Math.cos(a) * 0.12, 0.32 + tall, z + Math.sin(a) * 0.12);
      l.rotation.set(Math.sin(a) * 0.5, a, Math.cos(a) * 0.5);
      p.add(l);
    }
  }

  private shelf(p: THREE.Group, y: number) {
    const wood = this.mat("#9b7653");
    this.box(0.8, 0.03, 0.2, wood, 0, y, WALL_Z + 0.11, p);
    const colours = ["#c25b56", "#5b7fa8", "#e0b252", "#6e9b78", "#8e6aa1", "#d98c5f"];
    let x = -0.36;
    for (let i = 0; i < 7; i++) {
      const w = 0.035 + ((i * 7) % 3) * 0.01, h = 0.17 + ((i * 5) % 4) * 0.025;
      const b = this.box(w, h, 0.14, this.mat(colours[i % colours.length]), x + w / 2, y + 0.015 + h / 2, WALL_Z + 0.1, p);
      if (i === 6) b.rotation.z = 0.35;
      x += w + 0.006;
    }
    const pot = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.04, 0.08, 12), this.mat("#efe6da"));
    pot.position.set(0.28, y + 0.055, WALL_Z + 0.11);
    p.add(pot);
    const bush = new THREE.Mesh(new THREE.SphereGeometry(0.075, 10, 8), this.mat("#5f8f57"));
    bush.position.set(0.28, y + 0.13, WALL_Z + 0.11);
    p.add(bush);
  }

  private art(colour: string, w: number, h: number): THREE.CanvasTexture {
    const c = document.createElement("canvas");
    c.width = 256; c.height = Math.round(256 * h / w);
    const x = c.getContext("2d")!;
    const g = x.createLinearGradient(0, 0, 0, c.height);
    g.addColorStop(0, "#fbe9d7"); g.addColorStop(1, colour);
    x.fillStyle = g; x.fillRect(0, 0, c.width, c.height);
    x.fillStyle = "#f7c873"; x.beginPath(); x.arc(c.width * 0.62, c.height * 0.42, c.width * 0.18, 0, Math.PI * 2); x.fill();
    x.fillStyle = "rgba(90,60,90,0.55)";
    x.beginPath(); x.moveTo(0, c.height * 0.8);
    for (let i = 0; i <= 8; i++) x.lineTo((c.width / 8) * i, c.height * (0.68 + 0.08 * Math.sin(i * 1.7)));
    x.lineTo(c.width, c.height); x.lineTo(0, c.height); x.fill();
    const t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    return t;
  }

  private poster(p: THREE.Group, y: number, colour: string) {
    const m = this.mat("#ffffff");
    m.map = this.art(colour, 0.46, 0.64);
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(0.46, 0.64), m);
    mesh.position.set(0, y, WALL_Z + 0.035);
    p.add(mesh);
  }

  private frame(p: THREE.Group, y: number, colour: string) {
    this.box(0.32, 0.26, 0.025, this.mat("#3b3634"), 0, y, WALL_Z + 0.045, p);
    const m = this.mat("#ffffff");
    m.map = this.art(colour, 0.26, 0.2);
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(0.26, 0.2), m);
    mesh.position.set(0, y, WALL_Z + 0.06);
    p.add(mesh);
  }

  private clock(p: THREE.Group, y: number) {
    const face = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.14, 0.03, 32), this.mat("#f7f3ec"));
    face.rotation.x = Math.PI / 2;
    face.position.set(0, y, WALL_Z + 0.05);
    p.add(face);
    const rim = new THREE.Mesh(new THREE.TorusGeometry(0.14, 0.012, 8, 32), this.mat("#3b3634"));
    rim.position.set(0, y, WALL_Z + 0.06);
    p.add(rim);
    const dark = this.mat("#2b2727");
    const hand = (len: number, w: number) => {
      const pivot = new THREE.Group();
      pivot.position.set(0, y, WALL_Z + 0.075);
      this.box(w, len, 0.006, dark, 0, len / 2, 0, pivot);
      p.add(pivot);
      return pivot;
    };
    this.clockHands.push({ h: hand(0.075, 0.014), m: hand(0.11, 0.009) });
  }

  private stringLights(p: THREE.Group, y: number) {
    const wire = this.mat("#4a4440");
    const bulbs = ["#ffd38a", "#ffb4a2", "#fff1b8"];
    const n = 17, span = 1.5;
    for (let i = 0; i < n; i++) {
      const t = i / (n - 1), x = (t - 0.5) * span, sag = 0.12 * Math.sin(Math.PI * t);
      const b = new THREE.Mesh(new THREE.SphereGeometry(0.018, 8, 6), this.glow(bulbs[i % 3], 1.6));
      b.position.set(x, y - sag - 0.03, WALL_Z + 0.06);
      p.add(b);
      if (i < n - 1) {
        const t2 = (i + 1) / (n - 1), x2 = (t2 - 0.5) * span, sag2 = 0.12 * Math.sin(Math.PI * t2);
        const seg = this.box(Math.hypot(x2 - x, sag - sag2), 0.004, 0.004, wire, (x + x2) / 2, y - (sag + sag2) / 2, WALL_Z + 0.06, p);
        seg.rotation.z = Math.atan2(-(sag2 - sag), x2 - x);
      }
    }
  }

  private rug(p: THREE.Group, colour: string, z = -0.4) {
    const rug = new THREE.Mesh(new THREE.CircleGeometry(0.9, 40), this.mat(colour, 1));
    rug.rotation.x = -Math.PI / 2;
    rug.scale.y = 0.6;
    rug.position.set(0, 0.005, z);
    p.add(rug);
  }

  private beanbag(p: THREE.Group, colour: string, z = -0.9) {
    const bag = new THREE.Mesh(new THREE.SphereGeometry(0.4, 20, 14), this.mat(colour));
    bag.scale.set(1, 0.62, 1);
    bag.position.set(0, 0.25, z);
    p.add(bag);
  }

  private desk(p: THREE.Group, z = -1.1) {
    const wood = this.mat("#a07b5a");
    this.box(1.1, 0.04, 0.55, wood, 0, 0.74, z, p);
    for (const sx of [-0.5, 0.5]) for (const sz of [-0.22, 0.22]) this.box(0.04, 0.72, 0.04, wood, sx, 0.36, z + sz, p);
    this.box(0.36, 0.24, 0.02, this.mat("#2b2d33"), 0.15, 0.92, z - 0.12, p);      // a little monitor
    this.box(0.06, 0.1, 0.06, this.mat("#2b2d33"), 0.15, 0.79, z - 0.12, p);
  }

  /** Free the GPU copies (the room is rebuilt when its furniture changes). */
  dispose() {
    this.group.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh) return;
      mesh.geometry.dispose();
      const m = mesh.material as THREE.MeshStandardMaterial;
      m.map?.dispose();
      m.dispose();
    });
  }

  // ----- every minute: sky, daylight, lamp, clock -----
  update(now: Date) {
    const elev = sunElevation(now, this.spec.latitude, this.spec.longitude);
    this.drawSky(now, elev);
    const day = Math.max(0, Math.min(1, (elev + 6) / 18));            // 0 at night, 1 in daylight
    const shade = 0.42 + 0.58 * day;
    for (const { m, base } of this.tinted) m.color.copy(base).multiplyScalar(shade);
    const lampOn = 1 - day;                                            // the lamp and lights come on as it gets dark
    for (const { m, colour, strength } of this.glows) {
      m.emissive.copy(colour);
      m.emissiveIntensity = 0.08 + lampOn * 0.9 * strength;
    }
    this.lamp.intensity = lampOn * 1.6;
    const h = now.getHours() % 12, mi = now.getMinutes();
    for (const c of this.clockHands) {
      c.h.rotation.z = -((h + mi / 60) / 12) * Math.PI * 2;
      c.m.rotation.z = -(mi / 60) * Math.PI * 2;
    }
  }

  private drawSky(now: Date, elev: number) {
    paintSky(this.skyCanvas, now, elev, this.stars);
    this.sky.needsUpdate = true;
  }
}
