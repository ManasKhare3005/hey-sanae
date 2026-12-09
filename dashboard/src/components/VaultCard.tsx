import { useEffect, useState } from "react";
import { api } from "../api";
import type { VaultInfo } from "../types";

/** The vault on the dashboard: names only. "Show" opens the laptop's vault window, which asks Windows Hello
 *  and can't be screenshotted; the value is never sent to this page (a browser page can't hide from capture). */
export default function VaultCard() {
  const [info, setInfo] = useState<VaultInfo | null>(null);
  const [label, setLabel] = useState("");
  const [value, setValue] = useState("");
  const [arming, setArming] = useState<string | null>(null);
  const [message, setMessage] = useState("");

  const load = () => api.vault().then(setInfo).catch((e) => setMessage(e instanceof Error ? e.message : "Couldn't load the vault"));
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!arming) return;
    const t = window.setTimeout(() => setArming(null), 4000);
    return () => window.clearTimeout(t);
  }, [arming]);
  const twice = async (key: string, run: () => Promise<unknown>, done: string) => {
    if (arming !== key) { setArming(key); return; }
    setArming(null);
    try { await run(); setMessage(done); load(); } catch (e) { setMessage(e instanceof Error ? e.message : "Didn't work"); }
  };
  const add = async () => {
    if (!label.trim() || !value) return;
    try {
      const r = await api.vaultAdd(label.trim(), value);
      setLabel(""); setValue("");
      setMessage(`${r.replaced ? "Updated" : "Locked"} ${r.label} in the vault.`);
      load();
    } catch (e) { setMessage(e instanceof Error ? e.message : "Couldn't save it"); }
  };

  return (
    <div className="vault-card">
      <div className="list-text">🔒 Vault</div>
      <p className="drawer-note">
        Passwords, PINs and codes, locked behind your face (Windows Hello) here and your fingerprint on a linked phone.
        Show opens a window that screenshots and screen sharing can't see; the value never comes to this page.
      </p>
      {message && <div className="privacy-msg">{message}</div>}
      {info && !info.ready && (
        <button className="btn primary" onClick={() => api.vaultSetup().then(() => setMessage("Look at the camera: the setup window is open.")).catch(() => {})}>
          Set up the vault
        </button>
      )}
      {info?.ready && (
        <>
          <div className="list">
            {info.items.length === 0 && <div className="label dim">Nothing in it yet.</div>}
            {info.items.map((i) => (
              <div key={i.id} className="list-row static privacy-row">
                <div className="privacy-text"><div className="list-text">{i.label}</div></div>
                <button className="btn" onClick={() => api.vaultShow(i.id).then(() => setMessage("Look at the camera.")).catch(() => {})}>Show</button>
                <button className={`btn ${arming === i.id ? "deny" : ""}`} onClick={() => twice(i.id, () => api.vaultDelete(i.id), `Deleted ${i.label}.`)}>
                  {arming === i.id ? "Click again to delete" : "Delete"}
                </button>
              </div>
            ))}
          </div>
          <div className="add-row vault-add">
            <input className="field" placeholder="What it is (e.g. wifi password)" value={label} onChange={(e) => setLabel(e.target.value)} />
            <input className="field" type="password" autoComplete="new-password" placeholder="The password / PIN" value={value}
                   onChange={(e) => setValue(e.target.value)} onKeyDown={(e) => e.key === "Enter" && add()} />
            <button className="btn primary" onClick={add}>Lock it in</button>
          </div>
          {info.phones.length > 0 && (
            <div className="list">
              <div className="label dim">Phones that can open it (with a fingerprint)</div>
              {info.phones.map((p) => (
                <div key={p.kid} className="list-row static privacy-row">
                  <div className="privacy-text"><div className="list-text">{p.name}</div><div className="label dim">linked {p.added.slice(0, 10)}</div></div>
                  <button className={`btn ${arming === p.kid ? "deny" : ""}`} onClick={() => twice(p.kid, () => api.vaultUnlink(p.kid), `Unlinked ${p.name}.`)}>
                    {arming === p.kid ? "Click again to unlink" : "Unlink"}
                  </button>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
