"""Proposal intake: every action passes through here, gets a policy decision and an audit entry.

`propose()` is the only way an action gets executed. Callers give an idempotency key that names the
logical action, so the same claim processed twice yields the same proposal, never a second query or
a second fix. Before the policy decides, this module computes two facts itself instead of trusting
the proposer: the real change in the claim total, and whether every quoted piece of evidence exists
in the clinic's own note.
"""

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select

from claimmend import audit, runtime
from claimmend.domain.actions import (
    CLAIM_CHANGES,
    Action,
    ActionEnvelope,
    ApplyClaimFix,
    DraftAppeal,
    DraftInformationMessage,
    SendDoctorQuery,
)
from claimmend.domain.cases import CaseState
from claimmend.domain.policy import Decision, Outcome, PolicyContext, evaluate
from claimmend.fixes import SetSupportingText, SetVitalSign, apply_fix
from claimmend.keys import bundle_version, fit
from claimmend.models import ClaimCase, Message, Proposal
from claimmend.services import Services

_STATUS = {
    Outcome.ALLOW: "approved",
    Outcome.APPROVE: "pending",
    Outcome.DEFER: "deferred",
    Outcome.SHADOW: "shadowed",
    Outcome.DENY: "denied",
}


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def quotes_of(action: Action) -> list[str]:
    quotes: list[str] = []
    if isinstance(action, ApplyClaimFix):
        quotes += action.evidence
        if isinstance(action.fix, SetSupportingText):
            quotes.append(action.fix.text)
    elif isinstance(action, DraftAppeal | DraftInformationMessage):
        quotes += action.evidence
    return quotes


_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")


def is_grounded(action: Action, note_text: str | None) -> bool:
    """Every quote must appear word for word (whitespace and case aside) in the note."""
    quotes = quotes_of(action)
    if isinstance(action, ApplyClaimFix) and isinstance(action.fix, SetVitalSign):
        # A vital sign is copied from the note: it must cite the note, and the number must be in the quote.
        value = action.fix.value.normalize()
        western = [q.translate(_ARABIC_DIGITS) for q in quotes]  # ٣٧٫٥ is 37.5
        numbers = {Decimal(n).normalize() for q in western for n in re.findall(r"[0-9]+(?:\.[0-9]+)?", q)}
        if not quotes or value not in numbers:
            return False
    if not quotes:
        return True
    source = normalise(note_text or "")
    return all(q.strip() and normalise(q) in source for q in quotes)


def _payer_allowed(svc: Services, case: ClaimCase | None) -> bool:
    if case is None:
        return True
    return svc.allow_list.find(case.payer_license) is not None


def _context(
    svc: Services, action: Action, case: ClaimCase | None, confidence: float | None
) -> PolicyContext:
    levels = runtime.autonomy_levels(svc.session, svc.profile)
    limits = svc.profile.queries
    queries_today = 0
    if case is not None and isinstance(action, SendDoctorQuery):
        local_midnight = runtime.local(svc.now).replace(hour=0, minute=0, second=0, microsecond=0)
        queries_today = svc.session.execute(
            select(func.count(Message.id)).where(
                Message.doctor_license == action.doctor_license,
                Message.direction == "out",
                Message.created_at >= local_midnight,
            )
        ).scalar_one()
    return PolicyContext(
        now_local=runtime.local(svc.now),
        kill_switch=runtime.kill_switch_on(svc.session),
        payer_allowed=_payer_allowed(svc, case),
        autonomy=levels[action.type],
        case_state=CaseState(case.state) if case else CaseState.CHECKED,
        confidence=confidence,
        grounded=is_grounded(action, case.note_text if case else None),
        queries_to_doctor_today=queries_today,
        max_queries_per_doctor=limits.max_per_doctor_per_day,
        quiet_hours=limits.quiet_hours,
        clinic_sessions=tuple(limits.clinic_sessions),
    )


IDEMPOTENCY_KEY_LENGTH = 80  # the column size in models.Proposal


def propose(
    svc: Services,
    action: Action,
    *,
    key: str,
    source: str,
    rationale: str,
    confidence: float | None = None,
    actor: str = "system",
) -> Proposal:
    case = svc.session.get(ClaimCase, action.case_id)
    version = bundle_version(case.bundle) if case is not None and action.type in CLAIM_CHANGES else None
    if version is not None:
        key = f"{key}@{version}"  # a change is proposed again on every new version of the claim
    key = fit(key, IDEMPOTENCY_KEY_LENGTH)
    existing = svc.session.execute(
        select(Proposal).where(Proposal.idempotency_key == key)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    if isinstance(action, ApplyClaimFix) and case is not None:
        # The real value change, computed here, not taken from the proposer.
        _, delta = apply_fix(case.bundle, action.fix)
        action = action.model_copy(update={"value_delta": delta})
    decision: Decision = evaluate(action, _context(svc, action, case, confidence))
    proposal = Proposal(
        case_id=action.case_id,
        action_type=action.type,
        payload=ActionEnvelope(action=action).model_dump(mode="json")["action"],
        source=source,
        rationale=rationale,
        confidence=confidence,
        outcome=decision.outcome.value,
        reasons=list(decision.reasons),
        approver_role=decision.approver_role,
        approvals_needed=decision.approvals_needed,
        value_delta=action.value_delta if isinstance(action, ApplyClaimFix) else 0,
        status=_STATUS[decision.outcome],
        idempotency_key=key,
        bundle_version=version,
        retry_at=decision.retry_at,
        created_at=svc.now,
    )
    svc.session.add(proposal)
    svc.session.flush()
    audit.record(
        svc.session,
        actor=actor,
        event="proposal",
        entity="proposal",
        entity_id=proposal.id,
        data={
            "case_id": action.case_id,
            "action": proposal.payload,
            "source": source,
            "rationale": rationale,
            "confidence": confidence,
            "decision": decision.outcome.value,
            "reasons": list(decision.reasons),
            "value_delta": str(proposal.value_delta),
        },
        now=svc.now,
    )
    if decision.outcome is Outcome.ALLOW:
        from claimmend.executor import execute

        execute(svc, proposal, actor=actor)
    return proposal


def action_of(proposal: Proposal) -> Action:
    return ActionEnvelope.model_validate({"action": proposal.payload}).action


def reevaluate_deferred(svc: Services) -> int:
    """Deferred proposals whose time has come get a fresh policy decision.

    Approved proposals that execution deferred (quiet hours, daily cap) run now, without asking again.
    """
    from claimmend.executor import execute

    waiting = (
        svc.session.execute(
            select(Proposal).where(Proposal.status == "approved", Proposal.retry_at <= svc.now)
        )
        .scalars()
        .all()
    )
    for proposal in waiting:
        execute(svc, proposal, actor="system")
    due = (
        svc.session.execute(
            select(Proposal).where(Proposal.status == "deferred", Proposal.retry_at <= svc.now)
        )
        .scalars()
        .all()
    )
    for proposal in due:
        action = action_of(proposal)
        case = svc.session.get(ClaimCase, action.case_id)
        decision = evaluate(action, _context(svc, action, case, proposal.confidence))
        proposal.outcome, proposal.reasons = decision.outcome.value, list(decision.reasons)
        proposal.status, proposal.retry_at = _STATUS[decision.outcome], decision.retry_at
        proposal.approver_role, proposal.approvals_needed = (
            decision.approver_role,
            decision.approvals_needed,
        )
        audit.record(
            svc.session,
            actor="system",
            event="proposal_reevaluated",
            entity="proposal",
            entity_id=proposal.id,
            data={"decision": decision.outcome.value, "reasons": list(decision.reasons)},
            now=svc.now,
        )
        if decision.outcome is Outcome.ALLOW:
            execute(svc, proposal, actor="system")
    return len(due) + len(waiting)


def outbound_cooldown(svc: Services, doctor_license: str, hours: int = 20) -> bool:
    """True if this doctor already had a query recently (digest instead of another message)."""
    since = svc.now - timedelta(hours=hours)
    return (
        svc.session.execute(
            select(func.count(Message.id)).where(
                Message.doctor_license == doctor_license,
                Message.direction == "out",
                Message.created_at >= since,
            )
        ).scalar_one()
        > 0
    )
