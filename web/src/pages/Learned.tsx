import { useCallback, useEffect, useState } from "react";
import { api, type Learned as Row, type Me } from "../api";

export default function Learned({ me }: { me: Me }) {
  const [rows, setRows] = useState<Row[] | null>(null);
  const load = useCallback(() => { api.learned().then(setRows); }, []);
  useEffect(load, [load]);
  if (!rows) return <p className="muted">Loading…</p>;
  return (
    <div className="stack">
      <h1>Learned insurer rules</h1>
      <p className="muted">
        When an insurer rejects claims the rules did not expect, ClaimMend collects the evidence and proposes the
        contract parameter that explains it. It changes checking only after the owner approves.
      </p>
      {rows.length === 0 && <p className="muted">Nothing learned yet.</p>}
      {rows.map((r) => (
        <div className="card" key={r.id}>
          <div className="row">
            <strong className="grow">{r.payer} · {r.rule}</strong>
            <span className={`state ${r.status}`}>{r.status}</span>
          </div>
          <p>{r.why}</p>
          <p className="small muted">Parameters {JSON.stringify(r.params)} · from {r.cases.length} case(s) · version {r.version}</p>
          {r.status === "proposed" && me.role === "owner" && (
            <div className="row">
              <button onClick={() => api.decideLearned(r.id, true).then(load)}>Approve</button>
              <button className="secondary" onClick={() => api.decideLearned(r.id, false).then(load)}>Reject</button>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
