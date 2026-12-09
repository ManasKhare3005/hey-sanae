import { useEffect, useState } from "react";
import { api, type MailRow } from "../api";
import { relative } from "../format";

/** Important email, sorted on this laptop by the local model: one line each, open in Gmail,
 *  and tell her when she got it wrong (she learns the sender after twice). */
export default function MailTab({ revision }: { revision: number }) {
  const [days, setDays] = useState(1);
  const [all, setAll] = useState(false);
  const [rows, setRows] = useState<MailRow[] | null>(null);
  const [message, setMessage] = useState("");
  const load = () => api.mail(days, all).then((r) => setRows(r.mail))
    .catch((e) => setMessage(e instanceof Error ? e.message : "Couldn't load the mail"));
  useEffect(() => { load(); }, [days, all, revision]);

  const label = async (m: MailRow, important: boolean) => {
    try {
      await api.mailLabel(m.id, important);
      setMessage(important ? `Got it: ${m.sender} is important.` : `Got it: ${m.sender} isn't important.`);
      load();
    } catch (e) { setMessage(e instanceof Error ? e.message : "Didn't work"); }
  };

  return (
    <div className="drawer-body">
      <p className="drawer-note">
        Sorted on this laptop by the local model (your mail never goes to a cloud AI). Every evening at 9 the
        important ones go to your phone. Wrong call? Tell her below; after twice for the same sender she remembers.
      </p>
      <div className="mail-filters">
        {[1, 7].map((d) => (
          <button key={d} className={`chip ${days === d ? "active" : ""}`} onClick={() => setDays(d)}>{d === 1 ? "Today" : "This week"}</button>
        ))}
        <button className={`chip ${all ? "active" : ""}`} onClick={() => setAll(!all)}>{all ? "Showing everything" : "Important only"}</button>
      </div>
      {message && <div className="privacy-msg">{message}</div>}
      <div className="list">
        {rows && rows.length === 0 && <div className="label dim">Nothing {all ? "" : "important "}here. 🎉</div>}
        {rows?.map((m) => (
          <div key={m.id} className={`list-row static mail-row ${m.important ? "imp" : ""}`}>
            <div className="privacy-text">
              <div className="list-text">{m.important ? "★ " : ""}{m.sender} · <span className="dim">{m.subject}</span></div>
              <div className="mail-summary">{m.summary}</div>
              <div className="label">{relative(m.date)}{m.why ? ` · ${m.why}` : ""}{m.account ? ` · ${m.account}` : ""}</div>
            </div>
            <div className="mail-actions">
              {m.link && <a className="btn" href={m.link} target="_blank" rel="noreferrer">Open</a>}
              {m.important
                ? <button className="btn" onClick={() => label(m, false)}>Not important</button>
                : <button className="btn" onClick={() => label(m, true)}>Important</button>}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
