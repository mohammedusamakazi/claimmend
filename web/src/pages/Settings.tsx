import { useCallback, useEffect, useState } from "react";
import { api, type Me, type Settings as Data } from "../api";

const LEVELS = ["Shadow (record only)", "Suggest (a person approves)", "Act (within limits)"];

export default function Settings({ me }: { me: Me }) {
  const [data, setData] = useState<Data | null>(null);
  const [audit, setAudit] = useState("");
  const owner = me.role === "owner";
  const load = useCallback(() => { api.settings().then(setData); }, []);
  useEffect(load, [load]);
  if (!data) return <p className="muted">Loading…</p>;

  return (
    <div className="stack">
      <h1>{data.clinic}</h1>
      <section className={`card kill ${data.kill_switch ? "on" : ""}`}>
        <div className="row">
          <div className="grow">
            <h2>Kill switch</h2>
            <p className="small muted">Stops every action at once. Checks keep running; nothing is sent or changed.</p>
          </div>
          <strong className={data.kill_switch ? "error" : "ok"}>{data.kill_switch ? "ON" : "off"}</strong>
          {owner && (
            <button className={data.kill_switch ? "" : "danger"} onClick={() => api.killSwitch(!data.kill_switch).then(load)}>
              {data.kill_switch ? "Turn off" : "Stop everything"}
            </button>
          )}
        </div>
      </section>

      <section>
        <h2>Autonomy</h2>
        <p className="small muted">Claim changes are capped at "suggest" in code, whatever is chosen here.</p>
        <table>
          <thead><tr><th>Action</th><th>Level</th></tr></thead>
          <tbody>
            {Object.entries(data.autonomy).map(([action, level]) => (
              <tr key={action}>
                <td>{action.replaceAll("_", " ")}</td>
                <td>
                  {owner ? (
                    <select value={level} onChange={(e) => api.setAutonomy(action, Number(e.target.value)).then(load)}>
                      {LEVELS.map((label, i) => <option key={i} value={i}>{label}</option>)}
                    </select>
                  ) : LEVELS[level]}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section>
        <h2>Payer allow-list (version {data.payer_list_version})</h2>
        <p className="small muted">Only claims for these payers are processed. The list is changed in the clinic configuration and audited.</p>
        <table>
          <thead><tr><th>Licence</th><th>Name</th><th>Model</th><th>Approved</th></tr></thead>
          <tbody>
            {data.payers.map((p) => (
              <tr key={p.license}><td>{p.license}</td><td>{p.name}</td><td>{p.model}</td><td className="small">{p.approved_by}, {p.approved_on}</td></tr>
            ))}
          </tbody>
        </table>
      </section>

      {owner && (
        <section>
          <h2>Audit log</h2>
          <button className="secondary" onClick={() => api.verifyAudit().then((r) =>
            setAudit(r.ok ? `Intact: ${r.checked} entries verified.` : `Broken at entry ${r.first_bad_id}: ${r.reason}`))}>
            Verify the hash chain
          </button>
          {audit && <p className={audit.startsWith("Intact") ? "ok" : "error"}>{audit}</p>}
        </section>
      )}
    </div>
  );
}
