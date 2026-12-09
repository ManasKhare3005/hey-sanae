import { useEffect, useState } from "react";
import { api } from "../api";

type Finding = { level: "ok" | "warn" | "fail"; area: string; text: string };
type Report = { enabled: boolean; running: boolean; last: { at: string; findings: Finding[]; problems: number } | null };

/** The weekly security check (securityscan.py): last report, and run one now. */
export default function SecurityCard() {
  const [r, setR] = useState<Report | null>(null);
  const load = () => api.security().then(setR).catch(() => {});
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!r?.running) return;
    const t = window.setInterval(load, 5000);
    return () => window.clearInterval(t);
  }, [r?.running]);
  if (!r || !r.enabled) return null;
  const icon = { ok: "✓", warn: "!", fail: "✕" };
  return (
    <div className="vault-card">
      <div className="list-text">🛡 Weekly security check</div>
      <p className="drawer-note">
        Every Sunday evening: secrets kept by mistake, ports open to the network, plain files, package issues and the
        security tests. {r.last ? `Last run ${r.last.at.replace("T", " ")}.` : "Not run yet."}
      </p>
      {r.last && (
        <div className="list">
          {r.last.findings.map((f, i) => (
            <div key={i} className={`security-row ${f.level}`}>
              <span className="security-icon">{icon[f.level]}</span>
              <span><b>{f.area}</b> · {f.text}</span>
            </div>
          ))}
        </div>
      )}
      <button className="btn" disabled={r.running} onClick={() => api.securityScan().then(() => setR({ ...r, running: true })).catch(() => {})}>
        {r.running ? "Checking… (a few minutes)" : "Run it now"}
      </button>
    </div>
  );
}
