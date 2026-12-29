import { useState } from "react";
import { describe, type Me, type Proposal } from "../api";

const RANK: Record<string, number> = { operator: 0, billing: 1, coder: 2, owner: 3 };

// Who sees the buttons. The server is the authority: it refuses a second decision by the same
// person and completes a two-person approval only when one approver is the owner.
export function canDecide(p: Proposal, me: Me): boolean {
  if (p.status !== "pending") return false;
  const needed = p.approvals_needed >= 2 ? "billing" : p.approver_role ?? "billing";
  return (RANK[me.role] ?? 0) >= (RANK[needed] ?? 1);
}

export function ProposalCard({ proposal: p, me, onDecide }: {
  proposal: Proposal; me: Me; onDecide: (approve: boolean) => Promise<void> | void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const delta = Number(p.value_delta);
  const approved = p.approvals.filter((a) => a.decision === "approve").length;

  async function act(approve: boolean) {
    setBusy(true); setError("");
    try { await onDecide(approve); } catch (e) { setError(e instanceof Error ? e.message : "failed"); }
    setBusy(false);
  }

  return (
    <div className="card">
      <div className="row">
        <strong className="grow">{describe(p)}</strong>
        <span className="tag">{p.source}</span>
        <span className={`state ${p.status}`}>{p.status}</span>
      </div>
      {p.rationale && <p className="small muted">{p.rationale}</p>}
      {delta !== 0 && (
        <p className={delta > 0 ? "money-up" : "money-down"}>
          {delta > 0 ? "Raises" : "Lowers"} the claim by SAR {Math.abs(delta).toFixed(2)}
        </p>
      )}
      {p.status === "pending" && (
        <p className="small muted">
          Needs {p.approvals_needed >= 2 ? `two people, one of them the owner (${approved} of 2 so far)` : `the ${p.approver_role ?? "billing"} role`}
        </p>
      )}
      {p.reasons.length > 0 && p.status !== "pending" && <p className="small muted">{p.reasons.join("; ")}</p>}
      {canDecide(p, me) && (
        <div className="row">
          <button disabled={busy} onClick={() => act(true)}>Approve</button>
          <button disabled={busy} className="secondary" onClick={() => act(false)}>Reject</button>
        </div>
      )}
      {error && <p className="error small" role="alert">{error}</p>}
    </div>
  );
}
