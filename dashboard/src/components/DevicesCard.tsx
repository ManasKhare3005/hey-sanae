import { useEffect, useState } from "react";
import { api } from "../api";
import { relative } from "../format";

type Device = { id: string; name: string; kind: string; last_seen?: number; added?: number; legacy?: boolean };
type Ask = { id: string; name: string; code: string; ip: string; status: string };

/** Devices that may use Sanae (the phone, the old laptop...): approve new ones with your face, remove any. */
export default function DevicesCard() {
  const [devices, setDevices] = useState<Device[]>([]);
  const [asks, setAsks] = useState<Ask[]>([]);
  const [arming, setArming] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const load = () => api.devices().then((d) => { setDevices(d.devices); setAsks(d.requests); }).catch(() => {});
  useEffect(() => { load(); const t = window.setInterval(load, 3000); return () => window.clearInterval(t); }, []);
  useEffect(() => {
    if (!arming) return;
    const t = window.setTimeout(() => setArming(null), 4000);
    return () => window.clearTimeout(t);
  }, [arming]);

  const remove = async (d: Device) => {
    if (arming !== d.id) { setArming(d.id); return; }
    setArming(null);
    try {
      const r = await api.deviceRemove(d.id);
      setMessage(r.repair ? "The phone's key was replaced: pair it again from the Phone tab." : `Removed ${d.name}.`);
      load();
    } catch (e) { setMessage(e instanceof Error ? e.message : "Didn't work"); }
  };

  return (
    <div className="vault-card">
      <div className="list-text">💻 Devices</div>
      <p className="drawer-note">
        Everything that can use Sanae from elsewhere. A new one (your other laptop: open this laptop's Tailscale address in
        its browser, or the Sanae client) asks first and shows a code; approve it here with your face.
      </p>
      {message && <div className="privacy-msg">{message}</div>}
      {asks.map((a) => (
        <div key={a.id} className="list-row static privacy-row">
          <div className="privacy-text">
            <div className="list-text">{a.name} wants in</div>
            <div className="label">code {a.code.slice(0, 3)} {a.code.slice(3)} · from {a.ip || "?"}</div>
          </div>
          <button className="btn primary" disabled={a.status === "approving"}
            onClick={() => api.deviceApprove(a.id).then(() => setMessage("Look at the camera, then check the code.")).catch(() => {})}>
            {a.status === "approving" ? "Checking…" : "Approve"}
          </button>
          <button className="btn" onClick={() => api.deviceDeny(a.id).then(load).catch(() => {})}>Deny</button>
        </div>
      ))}
      <div className="list">
        {devices.length === 0 && <div className="label dim">Only this laptop.</div>}
        {devices.map((d) => (
          <div key={d.id} className="list-row static privacy-row">
            <div className="privacy-text">
              <div className="list-text">{d.name}</div>
              <div className="label">{d.legacy ? "paired by QR" : d.last_seen ? `seen ${relative(new Date(d.last_seen * 1000).toISOString())}` : "not used yet"}</div>
            </div>
            <button className={`btn ${arming === d.id ? "deny" : ""}`} onClick={() => remove(d)}>
              {arming === d.id ? "Click again to remove" : "Remove"}
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
