/** Using Sanae from another device (the old laptop): is this page on the laptop that runs her,
 *  and push-to-talk that records here and plays her reply here. */
let remote = false;
export const isRemote = () => remote;
export const setRemote = (r: boolean) => { remote = r; };

type Rec = { stop: () => Promise<Blob> };
let current: Rec | null = null;
const listeners = new Set<(on: boolean) => void>();
export const onTalking = (f: (on: boolean) => void) => { listeners.add(f); return () => { listeners.delete(f); }; };
const tell = (on: boolean) => listeners.forEach((f) => f(on));

function wav(chunks: Float32Array[], rate: number): Blob {
  const n = chunks.reduce((a, c) => a + c.length, 0);
  const buf = new ArrayBuffer(44 + n * 2);
  const v = new DataView(buf);
  const s = (o: number, t: string) => [...t].forEach((ch, i) => v.setUint8(o + i, ch.charCodeAt(0)));
  s(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); s(8, "WAVE"); s(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true);
  v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); s(36, "data"); v.setUint32(40, n * 2, true);
  let o = 44;
  for (const c of chunks) for (let i = 0; i < c.length; i++, o += 2) v.setInt16(o, Math.max(-1, Math.min(1, c[i])) * 0x7fff, true);
  return new Blob([buf], { type: "audio/wav" });
}

async function record(): Promise<Rec> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  const ctx = new AudioContext();
  const src = ctx.createMediaStreamSource(stream);
  const node = ctx.createScriptProcessor(4096, 1, 1);
  const chunks: Float32Array[] = [];
  node.onaudioprocess = (e) => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
  src.connect(node);
  node.connect(ctx.destination);
  return {
    stop: async () => {
      node.disconnect(); src.disconnect();
      stream.getTracks().forEach((t) => t.stop());
      const rate = ctx.sampleRate;
      await ctx.close();
      return wav(chunks, rate);
    },
  };
}

/** Click to start, click again to send (or after 30 s). Returns her reply text. */
export async function talk(): Promise<string | null> {
  if (!current) {
    current = await record();
    tell(true);
    const mine = current;
    window.setTimeout(() => { if (current === mine) void talk(); }, 30000);
    return null;
  }
  const rec = current;
  current = null;
  tell(false);
  const audio = await rec.stop();
  const res = await fetch("/api/voice", { method: "POST", body: audio, headers: { "Content-Type": "audio/wav" } });
  if (!res.ok) throw new Error(`couldn't send the recording (${res.status})`);
  const { reply } = (await res.json()) as { heard: string; reply: string };
  if (reply) {
    const v = await fetch("/api/speak", { method: "POST", body: JSON.stringify({ text: reply }), headers: { "Content-Type": "application/json" } });
    if (v.ok) void new Audio(URL.createObjectURL(await v.blob())).play();
  }
  return reply;
}

// the desktop client's hotkey calls this
(window as unknown as { sanaeTalk: () => Promise<unknown> }).sanaeTalk = () => talk().catch(() => null);
