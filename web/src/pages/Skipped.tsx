import { useEffect, useState } from "react";
import { api, type Skipped as Row } from "../api";

export default function Skipped() {
  const [rows, setRows] = useState<Row[] | null>(null);
  useEffect(() => { api.skipped().then((r) => setRows(r.cases)); }, []);
  if (!rows) return <p className="muted">Loading…</p>;
  return (
    <div className="stack">
      <h1>Skipped payers <span className="count">{rows.length}</span></h1>
      <p className="muted">
        Claims for payers that are not on this clinic's payer allow-list. ClaimMend records only the claim
        number and the reason; it stores no clinical data, runs no rule and reads no note for them.
      </p>
      {rows.length > 0 && (
        <table>
          <thead><tr><th>Claim</th><th>Payer</th><th>Service date</th><th>Reason</th></tr></thead>
          <tbody>
            {rows.map((r) => <tr key={r.id}><td>{r.claim}</td><td>{r.payer}</td><td>{r.service_date}</td><td>{r.reason}</td></tr>)}
          </tbody>
        </table>
      )}
    </div>
  );
}
