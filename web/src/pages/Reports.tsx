import { useEffect, useState } from "react";
import { api, type Report } from "../api";

function Bars({ rows }: { rows: { label: string; value: number; note?: string }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <div>
      {rows.map((r) => (
        <div className="bar-row" key={r.label}>
          <span className="reason">{r.label}</span>
          <div className="bar"><span style={{ width: `${(100 * r.value) / max}%` }} /></div>
          <span className="bar-value">{r.value}</span>
        </div>
      ))}
    </div>
  );
}

export default function Reports() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState<Report | null>(null);
  useEffect(() => { api.report(days).then(setData); }, [days]);
  if (!data) return <p className="muted">Loading…</p>;
  const fp = data.first_pass.acceptance;
  const caught = data.predicted_before_sending + data.missed_by_rules;
  return (
    <div className="stack">
      <div className="row">
        <h1 className="grow">Rejection X-ray</h1>
        <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {[7, 30, 90].map((d) => <option key={d} value={d}>Last {d} days</option>)}
        </select>
      </div>
      <div className="tiles">
        <div className="tile"><div className="muted small">Claims</div><div className="value">{data.claims}</div>
          <div className="small muted">SAR {data.value_sar}</div></div>
        <div className="tile"><div className="muted small">Accepted first time</div>
          <div className="value">{fp === null ? "–" : `${Math.round(fp * 100)}%`}</div>
          <div className="small muted">{data.first_pass.accepted} of {data.first_pass.responses} answered</div></div>
        <div className="tile"><div className="muted small">Staff time saved</div>
          <div className="value">{(data.staff_minutes_saved / 60).toFixed(1)} h</div>
          <div className="small muted">from executed actions</div></div>
        <div className="tile"><div className="muted small">Doctor queries</div>
          <div className="value">{data.doctor_queries.sent}</div>
          <div className="small muted">{data.doctor_queries.answered} answered</div></div>
      </div>
      <section>
        <h2>Why claims were rejected</h2>
        {data.rejections.length === 0 ? <p className="muted">No rejections in this period.</p> : (
          <Bars rows={data.rejections.map((r) => ({ label: r.reason, value: r.count }))} />
        )}
        {caught > 0 && (
          <p className="small muted">
            {data.predicted_before_sending} of {caught} rejection reasons had been flagged before sending;
            the rest feed learned insurer rules.
          </p>
        )}
      </section>
      <section className="two-col">
        <div>
          <h2>By insurer</h2>
          <table>
            <thead><tr><th>Insurer</th><th>Answered</th><th>Accepted first time</th></tr></thead>
            <tbody>
              {Object.entries(data.by_payer).map(([payer, c]) => (
                <tr key={payer}><td>{payer}</td><td>{c.responses ?? 0}</td><td>{c.accepted ?? 0}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <div>
          <h2>Rejections by doctor</h2>
          <Bars rows={Object.entries(data.rejections_by_doctor).map(([d, n]) => ({ label: d, value: n }))} />
        </div>
      </section>
      <p className="small muted">{data.skipped_payer} claim(s) skipped: payer not on the allow-list.</p>
    </div>
  );
}
