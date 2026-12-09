import { useEffect, useState } from "react";
import { api } from "../api";
import type { PrivacyCategory } from "../types";
import VaultCard from "./VaultCard";
import DevicesCard from "./DevicesCard";
import { isRemote } from "../remote";
import SecurityCard from "./SecurityCard";

/** Everything Sanae keeps on this laptop: see it, export it, delete it. */
export default function PrivacyTab() {
  const [cats, setCats] = useState<PrivacyCategory[]>([]);
  const [arming, setArming] = useState<string | null>(null);   // category waiting for the second click
  const [message, setMessage] = useState("");
  const [backup, setBackup] = useState<{ latest: string | null; encrypted?: boolean; code_pending?: boolean } | null>(null);
  useEffect(() => { api.backup().then(setBackup).catch(() => {}); }, []);

  const load = () => api.privacy().then(setCats).catch((e) => setMessage(e instanceof Error ? e.message : "Couldn't load"));
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!arming) return;
    const t = window.setTimeout(() => setArming(null), 4000);
    return () => window.clearTimeout(t);
  }, [arming]);

  const remove = async (id: string) => {
    if (arming !== id) { setArming(id); return; }
    setArming(null);
    try {
      const r = await api.privacyDelete(id);
      setMessage(r.message);
      load();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Couldn't delete");
    }
  };

  return (
    <div className="drawer-body">
      <p className="drawer-note">
        Everything below lives only on this laptop. Nothing is sent to a cloud service; the phone reaches it over your own
        Tailscale network. Export makes one zip (browser data, the phone token and secrets are left out).
      </p>
      <VaultCard />
      {!isRemote() && <DevicesCard />}
      <SecurityCard />
      {backup?.code_pending && (
        <div className="vault-card">
          <div className="list-text">🔑 Backup recovery code</div>
          <p className="drawer-note">
            Your backups are encrypted now. Their recovery code is the only way to open them on another laptop or after a
            Windows reset. It's shown once, after Windows Hello, in a window screenshots can't see.
          </p>
          <button className="btn primary" onClick={() => api.backupShowCode().then(() => {
            setMessage("Look at the camera: the code window is open.");
            window.setTimeout(() => api.backup().then(setBackup).catch(() => {}), 60000);
          }).catch(() => {})}>Show it once</button>
        </div>
      )}
      {backup && backup.latest && (
        <div className="label dim">Last backup {backup.latest}{backup.encrypted ? " · encrypted" : " · NOT encrypted"}</div>
      )}
      <a className="btn primary privacy-export" href="/api/privacy/export" download>⤓ Export everything</a>
      {message && <div className="privacy-msg">{message}</div>}
      <div className="list">
        {cats.map((c) => (
          <div key={c.id} className="list-row static privacy-row">
            <div className="privacy-text">
              <div className="list-text">{c.label} <span className="label dim">· {c.amount}</span></div>
              <div className="note-summary">{c.what}</div>
              <div className="label dim privacy-where">{c.where}</div>
            </div>
            <button className={`btn ${arming === c.id ? "deny" : ""}`} onClick={() => remove(c.id)}>
              {arming === c.id ? "Click again to delete" : "Delete"}
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
