import { useEffect, useState } from "react";
import { assistantName } from "../name";

/** Another device opened the dashboard: ask for a key, show the code, wait for the approval on the laptop. */
export default function PairScreen() {
  const [name, setName] = useState(() => localStorage.getItem("sanae-device-name") || "My other laptop");
  const [ask, setAsk] = useState<{ id: string; code: string; secret: string } | null>(null);
  const [status, setStatus] = useState("");

  const request = async () => {
    const bytes = crypto.getRandomValues(new Uint8Array(24));
    const secret = btoa(String.fromCharCode(...bytes)).replace(/[+/=]/g, "x");
    localStorage.setItem("sanae-device-name", name);
    const res = await fetch("/api/devices/request", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, kind: "laptop", secret }) });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) { setStatus(body.detail || "Couldn't ask."); return; }
    setAsk({ id: body.id, code: body.code, secret });
    setStatus("waiting");
  };

  useEffect(() => {
    if (!ask) return;
    const t = window.setInterval(async () => {
      const r = await fetch(`/api/devices/request/${ask.id}?secret=${encodeURIComponent(ask.secret)}`).then((x) => x.json()).catch(() => null);
      if (!r) return;
      if (r.status === "approved") { window.clearInterval(t); location.reload(); }
      else if (r.status === "denied" || r.status === "expired" || r.status === "unknown") {
        window.clearInterval(t); setAsk(null); setStatus(r.status === "denied" ? "Not approved." : "That code ran out. Ask again.");
      }
    }, 2000);
    return () => window.clearInterval(t);
  }, [ask]);

  return (
    <div className="pair-screen">
      <div className="pair-box panel">
        <h1>Use {assistantName()} here</h1>
        {!ask ? (
          <>
            <p className="drawer-note">This device isn't paired yet. Name it, ask, then approve it on the laptop that runs {assistantName()}
              (Privacy tab, with your face).</p>
            <input value={name} onChange={(e) => setName(e.target.value)} maxLength={40} aria-label="Device name" />
            <button className="btn primary" onClick={request} disabled={!name.trim()}>Ask for access</button>
          </>
        ) : (
          <>
            <p className="drawer-note">On the laptop: Privacy tab → Devices → Approve. Check it shows this code:</p>
            <div className="pair-code">{ask.code.slice(0, 3)} {ask.code.slice(3)}</div>
            <div className="label dim">Waiting… (5 minutes)</div>
          </>
        )}
        {status && status !== "waiting" && <div className="privacy-msg">{status}</div>}
      </div>
    </div>
  );
}
