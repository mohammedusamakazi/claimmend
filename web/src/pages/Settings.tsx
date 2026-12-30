import { useCallback, useEffect, useState } from "react";
import { api, type Me, type Settings as Data, type UserRow } from "../api";

const LEVELS = ["Shadow (record only)", "Suggest (a person approves)", "Act (within limits)"];

function AddUser() {
  const [form, setForm] = useState({ username: "", role: "billing", password: "" });
  const [note, setNote] = useState("");
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api.addUser(form.username, form.role, form.password);
      setNote(`Added ${form.username} (${form.role}).`);
      setForm({ username: "", role: "billing", password: "" });
    } catch (err) {
      setNote(err instanceof Error ? err.message : "Could not add the user");
    }
  }
  return (
    <section>
      <h2>Users</h2>
      <form className="row" onSubmit={submit}>
        <label>Username<input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} /></label>
        <label>Role
          <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
            {["operator", "billing", "coder", "owner"].map((r) => <option key={r}>{r}</option>)}
          </select>
        </label>
        <label>Password (12+ characters)<input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></label>
        <button type="submit">Add user</button>
      </form>
      {note && <p className="small">{note}</p>}
    </section>
  );
}

function Users({ me }: { me: Me }) {
  const [rows, setRows] = useState<UserRow[]>([]);
  const [note, setNote] = useState("");
  const load = useCallback(() => { api.users().then(setRows).catch((e) => setNote(String(e))); }, []);
  useEffect(load, [load]);
  async function run(task: Promise<unknown>, done: string) {
    try { await task; setNote(done); load(); } catch (err) { setNote(err instanceof Error ? err.message : "Failed"); }
  }
  function reset(username: string) {
    const password = window.prompt(`New password for ${username} (12+ characters). Their open sessions end.`);
    if (password) run(api.setPassword(username, password), `Password set for ${username}.`);
  }
  return (
    <section>
      <h2>People with access</h2>
      <table>
        <thead><tr><th>User</th><th>Role</th><th>Status</th><th /></tr></thead>
        <tbody>
          {rows.map((u) => (
            <tr key={u.username}>
              <td>{u.username}</td><td>{u.role}</td><td>{u.disabled ? "Disabled" : "Active"}</td>
              <td className="row">
                {u.username !== me.username && (
                  <>
                    <button className="secondary" onClick={() => reset(u.username)}>Set password</button>
                    <button className="secondary" onClick={() => run(api.disableUser(u.username, !u.disabled),
                      `${u.username} ${u.disabled ? "enabled" : "disabled"}.`)}>
                      {u.disabled ? "Enable" : "Disable"}
                    </button>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {note && <p className="small">{note}</p>}
    </section>
  );
}

function OwnPassword({ me }: { me: Me }) {
  const [form, setForm] = useState({ current: "", next: "" });
  const [note, setNote] = useState("");
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api.setPassword(me.username, form.next, form.current);
      setNote("Password changed. Other sessions of yours have ended.");
      setForm({ current: "", next: "" });
    } catch (err) {
      setNote(err instanceof Error ? err.message : "Could not change the password");
    }
  }
  return (
    <section>
      <h2>Your password</h2>
      <form className="row" onSubmit={submit}>
        <label>Current<input type="password" value={form.current} onChange={(e) => setForm({ ...form, current: e.target.value })} /></label>
        <label>New (12+ characters)<input type="password" value={form.next} onChange={(e) => setForm({ ...form, next: e.target.value })} /></label>
        <button type="submit">Change</button>
      </form>
      {note && <p className="small">{note}</p>}
    </section>
  );
}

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

      {owner && <Users me={me} />}
      {owner && <AddUser />}
      <OwnPassword me={me} />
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
