import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Queue as QueueData } from "../api";

const TABS: [string, string][] = [
  ["", "All work"],
  ["waiting_staff", "Needs staff"],
  ["waiting_doctor", "Waiting on doctor"],
  ["checked", "Checked"],
  ["ready", "Ready to send"],
  ["sent", "Sent"],
  ["rejected", "Rejected"],
  ["triaged", "Triaged"],
  ["fix_drafted", "Fix drafted"],
];

export default function Queue() {
  const [state, setState] = useState("");
  const [data, setData] = useState<QueueData | null>(null);
  const [note, setNote] = useState("");
  const load = useCallback(() => { api.queue(state || undefined).then(setData); }, [state]);
  useEffect(load, [load]);

  async function poll() {
    const r = await api.poll();
    setNote(`Read ${r.read} item(s) from the HIS: ${r.processed} processed, ${r.waiting} waiting, ${r.failed} failed.`);
    load();
  }

  return (
    <div className="stack">
      <div className="row">
        <h1 className="grow">Claims</h1>
        <button className="secondary" onClick={poll}>Read from HIS</button>
      </div>
      {note && <p className="muted small">{note}</p>}
      <div className="tabs" role="tablist">
        {TABS.map(([key, label]) => (
          <button key={key} className={state === key ? "active" : ""} onClick={() => setState(key)}>
            {label}{key && data?.counts[key] ? <span className="count">{data.counts[key]}</span> : null}
          </button>
        ))}
      </div>
      {!data ? <p className="muted">Loading…</p> : data.cases.length === 0 ? (
        <p className="muted">Nothing here.</p>
      ) : (
        <table>
          <thead>
            <tr><th>Claim</th><th>Service date</th><th>Payer</th><th>State</th><th>Problems</th><th>Total (SAR)</th><th>Submit by</th></tr>
          </thead>
          <tbody>
            {data.cases.map((c) => (
              <tr key={c.id}>
                <td><Link to={`/cases/${c.id}`}>{c.claim}</Link></td>
                <td>{c.service_date}</td>
                <td>{c.payer}</td>
                <td><span className={`state ${c.state}`}>{c.state.replace("_", " ")}</span></td>
                <td>
                  {c.reasons.map((r) => <span key={r} className="reason">{r} </span>)}
                  {c.warnings > 0 && <span className="warn small"> {c.warnings} warning(s)</span>}
                </td>
                <td>{c.total}</td>
                <td className="small">{c.deadline ? c.deadline.slice(0, 10) : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
