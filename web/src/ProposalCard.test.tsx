import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { describe as sentence, type Me, type Proposal } from "./api";
import { ProposalCard, canDecide } from "./pages/ProposalCard";

const base: Proposal = {
  id: 7, case_id: 3, action: "apply_claim_fix",
  payload: { fix: { kind: "replace_service_code", sequence: 1, code: "DEMO-FUP", display: "Follow-up consultation" } },
  source: "rules", rationale: "CV-1-9: consultation 5 days after the last one", confidence: null,
  outcome: "approve", reasons: [], approver_role: "coder", approvals_needed: 1, approvals: [],
  value_delta: "-172.50", status: "pending", staff_verdict: null, result: {}, created_at: null,
};
const billing: Me = { username: "bea", role: "billing", demo: false };
const coder: Me = { username: "cody", role: "coder", demo: false };

describe("ProposalCard", () => {
  afterEach(cleanup);

  it("explains the change in plain words and shows the money effect", () => {
    render(<ProposalCard proposal={base} me={coder} onDecide={() => {}} />);
    expect(screen.getByText("Bill line 1 as DEMO-FUP (Follow-up consultation)")).toBeTruthy();
    expect(screen.getByText("Lowers the claim by SAR 172.50")).toBeTruthy();
    expect(screen.getByText("Needs the coder role")).toBeTruthy();
  });

  it("hides the buttons from a role that may not decide", () => {
    expect(canDecide(base, billing)).toBe(false);
    render(<ProposalCard proposal={base} me={billing} onDecide={() => {}} />);
    expect(screen.queryByText("Approve")).toBeNull();
  });

  it("flags an increase and the two-person rule", () => {
    const raise = { ...base, payload: { fix: { kind: "set_item_quantity", sequence: 1, quantity: "2" } },
      approver_role: "owner", approvals_needed: 2, value_delta: "172.50" };
    const onDecide = vi.fn();
    render(<ProposalCard proposal={raise} me={billing} onDecide={onDecide} />);
    expect(screen.getByText("Raises the claim by SAR 172.50")).toBeTruthy();
    expect(screen.getByText(/two people, one of them the owner \(0 of 2/)).toBeTruthy();
    fireEvent.click(screen.getByText("Approve"));
    expect(onDecide).toHaveBeenCalledWith(true);
  });

  it("describes non-fix actions", () => {
    expect(sentence({ ...base, action: "mark_ready", payload: {} })).toBe("Mark ready to send from the HIS");
  });
});
