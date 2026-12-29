import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Me, type Proposal } from "../api";
import { ProposalCard } from "./ProposalCard";

export default function Approvals({ me }: { me: Me }) {
  const [items, setItems] = useState<Proposal[] | null>(null);
  const [shadow, setShadow] = useState<Proposal[]>([]);
  const load = useCallback(() => {
    api.proposals("pending").then(setItems);
    api.proposals("shadowed").then((rows) => setShadow(rows.filter((p) => !p.staff_verdict)));
  }, []);
  useEffect(load, [load]);

  if (!items) return <p className="muted">Loading…</p>;
  return (
    <div className="stack">
      <section>
        <h1>Waiting for a decision <span className="count">{items.length}</span></h1>
        {items.length === 0 && <p className="muted">Nothing waiting.</p>}
        {items.map((p) => (
          <div key={p.id}>
            {p.case_id && <Link className="small" to={`/cases/${p.case_id}`}>Case {p.case_id}</Link>}
            <ProposalCard proposal={p} me={me} onDecide={async (ok) => { await api.decide(p.id, ok); load(); }} />
          </div>
        ))}
      </section>
      {shadow.length > 0 && (
        <section>
          <h2>Shadow mode: would you have done this?</h2>
          <p className="small muted">Recorded, not done. Your answers decide when an action may run by itself.</p>
          {shadow.map((p) => (
            <div className="card" key={p.id}>
              <ProposalCard proposal={p} me={me} onDecide={() => {}} />
              <div className="row">
                {(["agree", "disagree", "critical"] as const).map((v) => (
                  <button key={v} className={v === "agree" ? "" : "secondary"} onClick={() => api.verdict(p.id, v).then(load)}>{v}</button>
                ))}
              </div>
            </div>
          ))}
        </section>
      )}
    </div>
  );
}
