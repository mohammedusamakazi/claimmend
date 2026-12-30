import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, type CaseDetail as Detail, type Me } from "../api";
import { ProposalCard } from "./ProposalCard";

const ARABIC = /[\u0600-\u06FF]/;

export default function CaseDetail({ me }: { me: Me }) {
  const id = Number(useParams().id);
  const [data, setData] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => { api.caseDetail(id).then(setData).catch((e) => setError(String(e))); }, [id]);
  useEffect(load, [load]);

  if (error) return <p className="error">{error}</p>;
  if (!data) return <p className="muted">Loading…</p>;
  const c = data.case;

  if (data.skip_reason) {
    return (
      <div className="stack">
        <h1>{c.claim}</h1>
        <p>Skipped: {data.skip_reason}. Payer {c.payer}. No clinical data was stored or read for this claim.</p>
      </div>
    );
  }

  if (data.restricted) {
    return (
      <div className="stack">
        <h1>{c.claim}</h1>
        <p>State {c.state}. Payer {c.payer}. The operator role sees whether checks ran, not the patient, note or claim lines.</p>
        <table>
          <thead><tr><th>Rule</th><th>Reason</th><th>Severity</th><th>Status</th></tr></thead>
          <tbody>
            {(data.restricted_findings ?? []).map((f, i) => (
              <tr key={i}><td>{f.rule}</td><td>{f.reason}</td><td>{f.severity}</td><td>{f.status}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  const open = (data.findings ?? []).filter((f) => f.status === "open");
  const closed = (data.findings ?? []).filter((f) => f.status !== "open");
  const pending = (data.proposals ?? []).filter((p) => p.status === "pending");
  const done = (data.proposals ?? []).filter((p) => p.status !== "pending");

  return (
    <div className="stack">
      <div className="row">
        <h1 className="grow">{c.claim}</h1>
        <span className={`state ${c.state}`}>{c.state.replace("_", " ")}</span>
        <button className="secondary" onClick={() => api.recheck(id).then(load)}>Check again</button>
        {c.state === "ready" && <button onClick={() => api.markSent(id).then(load)}>I sent it from the HIS</button>}
      </div>
      <p className="muted small">
        Encounter {c.encounter} · payer {c.payer} · doctor {c.doctor} · served {c.service_date} · SAR {c.total}
        {c.deadline && <> · submit by {c.deadline.slice(0, 10)}</>}
      </p>
      {c.escalation && <p className="warn">{c.escalation}</p>}

      <div className="two-col">
        <section>
          <h2>Problems found <span className="count">{open.length}</span></h2>
          {open.length === 0 && <p className="ok">No open problems.</p>}
          {open.map((f) => (
            <div className="card" key={f.id}>
              <div className="row">
                <span className={`sev ${f.severity}`}>{f.severity}</span>
                <span className="reason">{f.reason}</span>
                <span className="small muted grow">{f.rule}{f.item ? ` · line ${f.item}` : ""}</span>
              </div>
              <p>{f.message}</p>
            </div>
          ))}
          {closed.length > 0 && <p className="small muted">{closed.length} resolved</p>}

          <h2>Proposed changes</h2>
          {pending.length === 0 && <p className="muted">Nothing waiting for a decision.</p>}
          {pending.map((p) => (
            <ProposalCard key={p.id} proposal={p} me={me} onDecide={async (ok) => { await api.decide(p.id, ok); load(); }} />
          ))}
          {(data.drafts ?? []).length > 0 && (
            <>
              <h2>Drafts to send yourself</h2>
              <p className="small muted">ClaimMend never sends these. Edit, then send from the HIS or the insurer portal.</p>
              {data.drafts!.map((d) => (
                <div className="card" key={d.id}>
                  <div className="row"><strong className="grow">{d.kind.replace("_", " ")}</strong>
                    {d.reason_codes.map((r) => <span key={r} className="reason">{r}</span>)}
                    <button className="secondary" onClick={() => navigator.clipboard.writeText(d.text)}>Copy</button>
                  </div>
                  <div className="note">{d.text}</div>
                </div>
              ))}
            </>
          )}
          {done.length > 0 && (
            <details>
              <summary className="small muted">{done.length} earlier proposal(s)</summary>
              {done.map((p) => <ProposalCard key={p.id} proposal={p} me={me} onDecide={() => {}} />)}
            </details>
          )}
        </section>

        <section>
          {data.claim && (
            <>
              <h2>Claim</h2>
              <p className="small muted">Patient {data.claim.patient} · {data.claim.gender}, {data.claim.age} · specialty {data.claim.specialty}</p>
              <table>
                <thead><tr><th>#</th><th>Service</th><th>Date</th><th>Qty</th><th>Net</th></tr></thead>
                <tbody>
                  {data.claim.items.map((i) => (
                    <tr key={i.sequence}><td>{i.sequence}</td><td>{i.code}<div className="small muted">{i.display}</div></td>
                      <td>{i.serviced}</td><td>{i.quantity ?? "missing"}</td><td>{i.net}</td></tr>
                  ))}
                </tbody>
              </table>
              <h3>Diagnoses</h3>
              <ul className="plain">
                {data.claim.diagnoses.map((d) => <li key={d.sequence}><span className="reason">{d.code}</span> {d.display} <span className="muted small">({d.type ?? "no type"})</span></li>)}
              </ul>
            </>
          )}
          {data.note && (
            <>
              <h3>Doctor's note</h3>
              <div className="note" dir={ARABIC.test(data.note) ? "rtl" : "ltr"}>{data.note}</div>
            </>
          )}
          {(data.messages ?? []).length > 0 && (
            <>
              <h3>Messages with the doctor</h3>
              <div className="thread">
                {data.messages!.map((m, i) => <div key={i} className={`bubble ${m.direction}`}>{m.body}<div className="small muted">{m.channel} · {m.at.slice(0, 16)}</div></div>)}
              </div>
            </>
          )}
          <details>
            <summary className="small muted">Audit trail ({(data.audit ?? []).length})</summary>
            <ul className="plain small">
              {(data.audit ?? []).map((a, i) => <li key={i}>{a.at.slice(0, 19)} · {a.actor} · {a.event}</li>)}
            </ul>
          </details>
        </section>
      </div>
    </div>
  );
}
