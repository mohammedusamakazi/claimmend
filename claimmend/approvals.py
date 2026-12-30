"""Human decisions on proposals: one person, or two for changes that raise a claim.

Roles: billing staff approve documentation and billing fixes; a coder (or the owner) approves code
changes; changes that raise the claim amount need two different people, one of them the owner. The
same person can never give both approvals.
"""

from __future__ import annotations

from sqlalchemy import select

from claimmend import audit
from claimmend.executor import execute
from claimmend.models import Approval, Proposal, User
from claimmend.services import Services

ROLE_RANK = {"billing": 1, "coder": 2, "owner": 3}


class ApprovalError(PermissionError):
    pass


def _check_role(proposal: Proposal, user: User) -> None:
    needed = proposal.approver_role or "billing"
    if proposal.approvals_needed >= 2:
        return  # either approver may be billing/coder; the owner condition is checked on completion
    if ROLE_RANK.get(user.role, 0) < ROLE_RANK.get(needed, 1):
        raise ApprovalError(f"this action needs the {needed} role")


def decide(svc: Services, proposal: Proposal, user: User, approve: bool, comment: str = "") -> Proposal:
    # Lock the row: two people approving at once must see each other's approval (PostgreSQL).
    proposal = svc.session.execute(
        select(Proposal)
        .where(Proposal.id == proposal.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()
    if proposal.status != "pending":
        raise ApprovalError(f"proposal is {proposal.status}, not pending")
    if user.role not in ROLE_RANK:
        raise ApprovalError("only billing, coder or owner roles decide on proposals")
    already = svc.session.execute(
        select(Approval).where(Approval.proposal_id == proposal.id, Approval.user_id == user.id)
    ).scalar_one_or_none()
    if already is not None:
        raise ApprovalError("the same person cannot decide twice on one proposal")
    _check_role(proposal, user)
    svc.session.add(
        Approval(
            proposal_id=proposal.id,
            user_id=user.id,
            role=user.role,
            decision="approve" if approve else "reject",
            comment=comment,
            created_at=svc.now,
        )
    )
    svc.session.flush()
    svc.session.refresh(proposal)
    audit.record(
        svc.session,
        actor=f"user:{user.username}",
        event="proposal_decided",
        entity="proposal",
        entity_id=proposal.id,
        data={"approve": approve, "role": user.role, "comment": comment},
        now=svc.now,
    )
    if not approve:
        proposal.status = "rejected"
        return proposal
    approvers = [x for x in proposal.approvals if x.decision == "approve"]
    enough = len({x.user_id for x in approvers}) >= max(1, proposal.approvals_needed)
    if proposal.approvals_needed >= 2:
        enough = enough and any(x.role == "owner" for x in approvers)
    if enough:
        proposal.status = "approved"
        execute(svc, proposal, actor=f"user:{user.username}")
    return proposal


def record_verdict(svc: Services, proposal: Proposal, user: User, verdict: str) -> None:
    """Shadow mode: staff say whether a recorded proposal was right (agree / disagree / critical)."""
    if verdict not in {"agree", "disagree", "critical"}:
        raise ValueError("verdict must be agree, disagree or critical")
    proposal.staff_verdict = verdict
    audit.record(
        svc.session,
        actor=f"user:{user.username}",
        event="shadow_verdict",
        entity="proposal",
        entity_id=proposal.id,
        data={"verdict": verdict},
        now=svc.now,
    )
