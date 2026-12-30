"""Executor: carries out allowed or approved proposals, exactly once.

Every external effect carries the proposal's idempotency key; an executed proposal never runs again.
Claim fixes are re-applied to the current draft and their value change is recomputed here: an
increase without two different approvers (one of them the owner) is refused, whatever the proposal
says. A failure marks the proposal `failed`, writes the audit log and escalates the case to a person.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from claimmend import audit, jobs
from claimmend.adapters.base import AdapterError
from claimmend.channels import ChannelError
from claimmend.domain import actions as a
from claimmend.domain.cases import CaseEvent, CaseState, can, transition
from claimmend.domain.policy import Outcome, at_execution
from claimmend.fhir import systems as s
from claimmend.fixes import AddAttachment, FixError, apply_fix, claim_total
from claimmend.keys import bundle_version, fit
from claimmend.models import Approval, ClaimCase, Doctor, Draft, Finding, Message, Proposal
from claimmend.proposals import _context, action_of
from claimmend.services import Services


class ExecutionError(RuntimeError):
    pass


ELEMENT_NAMES = {
    s.CHIEF_COMPLAINT: ("chief complaint", "الشكوى الرئيسية"),
    "history-of-present-illness": ("history of present illness", "تاريخ المرض الحالي"),
    "patient-history": ("past medical history", "التاريخ المرضي"),
    "physical-examination": ("physical examination", "الفحص السريري"),
    "treatment-plan": ("treatment plan", "الخطة العلاجية"),
    "vital-signs": ("vital signs", "العلامات الحيوية"),
}


def apply_event(svc: Services, case: ClaimCase, event: CaseEvent, actor: str) -> bool:
    current = CaseState(case.state)
    if not can(current, event):
        return False
    new = transition(current, event)
    if new != current:
        case.state = new.value
        if new in FINISHED:
            _supersede_open(svc, case, f"case moved to {new.value}")
        if new is CaseState.CLOSED:
            case.closed_at = svc.now
        audit.record(
            svc.session,
            actor=actor,
            event="case_state",
            entity="case",
            entity_id=case.id,
            data={"from": current.value, "to": new.value, "event": event.value},
            now=svc.now,
        )
    return True


# Once a case is here, open claim changes and doctor queries for it can never apply.
# (Not "sent": a fix proposed before sending becomes the fix for the rejection if one comes back.)
FINISHED = frozenset({CaseState.APPROVED, CaseState.CLOSED, CaseState.SKIPPED_PAYER})


def _supersede_open(svc: Services, case: ClaimCase, reason: str) -> None:
    for proposal in svc.session.execute(
        select(Proposal).where(
            Proposal.case_id == case.id,
            Proposal.status.in_(["pending", "deferred"]),
            Proposal.action_type.in_(sorted(a.CLAIM_CHANGES | a.OUTBOUND_ACTIONS)),
        )
    ).scalars():
        proposal.status, proposal.result = "superseded", {"reason": reason}


def supersede_stale(svc: Services, case: ClaimCase) -> None:
    """Open claim changes computed on an older version of the claim are replaced, not executed."""
    current = bundle_version(case.bundle)
    for proposal in svc.session.execute(
        select(Proposal).where(
            Proposal.case_id == case.id,
            Proposal.status.in_(["pending", "deferred"]),
            Proposal.bundle_version.is_not(None),
            Proposal.bundle_version != current,
        )
    ).scalars():
        proposal.status, proposal.result = "superseded", {"reason": "the claim changed"}


def _write_back(svc: Services, case: ClaimCase, key: str) -> str:
    if svc.his is None:
        raise ExecutionError("no HIS adapter configured")
    return svc.his.write_draft(case.claim_identifier, case.bundle, key)


def _approvers(proposal: Proposal) -> list[Approval]:
    return [x for x in proposal.approvals if x.decision == "approve"]


def _apply_fix(svc: Services, case: ClaimCase, proposal: Proposal, action: a.ApplyClaimFix) -> dict[str, Any]:
    new_bundle, delta = apply_fix(case.bundle, action.fix)
    if delta > 0:
        approvers = _approvers(proposal)
        if len({x.user_id for x in approvers}) < 2 or not any(x.role == "owner" for x in approvers):
            raise ExecutionError(f"raises the claim by SAR {delta}: needs two people, one the owner")
    if action.fix.kind in OUTSIDE_CLAIM_FIXES and getattr(svc.his, "claim_only", False):
        # This HIS takes Claim drafts only: the change must be made in the HIS itself. Say so rather
        # than report a write that never happened; the finding stays open until the HIS sends it.
        return {"fix": action.fix.kind, "his_task": _his_task(action.fix), "draft": None}
    before = case.total
    case.bundle = new_bundle
    case.total = claim_total(new_bundle)
    for finding_id in action.finding_ids:
        finding = svc.session.get(Finding, finding_id)
        if finding is not None and finding.case_id == case.id:
            finding.status = "resolved"
    reference = _write_back(svc, case, proposal.idempotency_key)
    return {
        "fix": action.fix.kind,
        "before": str(before),
        "after": str(case.total),
        "value_delta": str(delta),
        "draft": reference,
    }


# Fixes that change a resource other than the Claim (the Patient).
OUTSIDE_CLAIM_FIXES = frozenset({"set_occupation"})


def _his_task(fix: Any) -> str:
    if fix.kind == "set_occupation":
        return f"Record the patient's occupation ({fix.occupation}) in the HIS, then send the claim again."
    return f"Make this change in the HIS: {fix.kind}"


def _doctor_channel(svc: Services, doctor: Doctor | None) -> tuple[str, str]:
    """The doctor's preferred channel among those this installation has configured, else in-app."""
    settings = svc.settings
    whatsapp_ready = bool(settings.whatsapp_phone_number_id and settings.whatsapp_token.get_secret_value())
    email_ready = bool(settings.email_enabled and settings.smtp_host)
    if doctor is not None and doctor.opted_in and doctor.phone and whatsapp_ready:
        return "whatsapp", doctor.phone
    if doctor is not None and doctor.opted_in and doctor.email and email_ready:
        return "email", doctor.email
    return "inapp", doctor.license if doctor else ""


def _send_query(svc: Services, case: ClaimCase, action: a.SendDoctorQuery, key: str) -> dict[str, Any]:
    doctor = svc.session.execute(
        select(Doctor).where(Doctor.license == action.doctor_license)
    ).scalar_one_or_none()
    language = doctor.language if doctor and doctor.language in {"en", "ar"} else "en"
    names = [ELEMENT_NAMES.get(e, (e, e))[1 if language == "ar" else 0] for e in action.elements]
    spec = svc.profile.templates[action.template]
    deadline = (
        case.service_date.isoformat() if case.deadline_at is None else case.deadline_at.date().isoformat()
    )
    slots = {"encounter": case.encounter, "elements": ", ".join(names), "deadline": deadline}
    text = spec.render(language, slots)
    channel, to = _doctor_channel(svc, doctor)
    existing = svc.session.execute(
        select(Message).where(Message.idempotency_key == fit(key, 80))
    ).scalar_one_or_none()
    if existing is not None:  # this proposal's message was already sent, on whatever channel
        return {"message_id": existing.external_id, "channel": existing.channel}
    provider_id = svc.channel(channel).send_template(
        to, spec.whatsapp_name, language, [slots.get(p, "") for p in spec.params], text
    )
    svc.session.add(
        Message(
            case_id=case.id,
            doctor_license=action.doctor_license,
            direction="out",
            channel=channel,
            external_id=key if channel == "inapp" else provider_id,
            idempotency_key=fit(key, 80),
            body=text,
            template=action.template,
            created_at=svc.now,
        )
    )
    apply_event(svc, case, CaseEvent.QUERY_SENT, "system")
    return {"channel": channel, "message_id": provider_id}


def _run(svc: Services, proposal: Proposal, action: a.Action) -> dict[str, Any]:
    case = svc.session.get(ClaimCase, action.case_id)
    if case is None:
        raise ExecutionError(f"case {action.case_id} not found")
    match action:
        case a.SendDoctorQuery():
            return _send_query(svc, case, action, proposal.idempotency_key)
        case a.ApplyClaimFix():
            result = _apply_fix(svc, case, proposal, action)
            from claimmend.intake import check_case  # the fixed draft is checked again at once

            check_case(svc, case)
            return result
        case a.AttachExistingDocument():
            case.bundle, _ = apply_fix(
                case.bundle,
                AddAttachment(
                    title=action.title,
                    url=action.url,
                    size=action.size,
                    hash=action.hash,
                    creation=action.creation,
                ),
            )
            return {
                "attached": action.title,
                "draft": _write_back(svc, case, proposal.idempotency_key),
            }
        case a.ScheduleRecheck():
            jobs.enqueue(
                svc.session,
                "check_case",
                {"case_id": case.id},
                action.at,
                dedupe_key=f"recheck:{proposal.idempotency_key}",
            )
            return {"at": action.at.isoformat()}
        case a.MarkReady():
            event = CaseEvent.CLEAN if case.state == CaseState.CHECKED else CaseEvent.FIXES_APPROVED
            if not apply_event(svc, case, event, "system"):
                raise ExecutionError(f"case is {case.state}; cannot mark ready")
            return {"draft": _write_back(svc, case, proposal.idempotency_key)}
        case a.WriteOff():
            case.escalation_reason = f"written off: {action.reason}"
            apply_event(svc, case, CaseEvent.NOT_FIXABLE, "system") or apply_event(
                svc, case, CaseEvent.CLOSE, "system"
            )
            return {"reason": action.reason}
        case a.DraftInformationMessage() | a.DraftAppeal():
            kind = "appeal" if isinstance(action, a.DraftAppeal) else "information_message"
            draft = Draft(
                case_id=case.id,
                kind=kind,
                text=action.text,
                evidence=list(action.evidence),
                reason_codes=list(getattr(action, "reason_codes", [])),
                created_at=svc.now,
            )
            svc.session.add(draft)
            svc.session.flush()
            apply_event(svc, case, CaseEvent.FIX_DRAFTED, "system")
            return {"draft_id": draft.id, "kind": kind}
        case a.Escalate():
            case.escalation_reason = action.reason
            apply_event(svc, case, CaseEvent.NEEDS_STAFF, "system")
            return {"reason": action.reason}
    raise ExecutionError(f"no executor for {action.type}")


def _lock(svc: Services, proposal: Proposal) -> Proposal:
    """Serialise decisions and executions on one proposal (PostgreSQL row lock; no-op in SQLite)."""
    locked = svc.session.execute(
        select(Proposal)
        .where(Proposal.id == proposal.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()
    return locked


def _refuse(svc: Services, proposal: Proposal, actor: str, status: str, reasons: list[str]) -> Proposal:
    proposal.status, proposal.retry_at = status, None
    proposal.result = {"refused": reasons}
    audit.record(
        svc.session,
        actor=actor,
        event="action_refused",
        entity="proposal",
        entity_id=proposal.id,
        data={"action": proposal.action_type, "status": status, "reasons": reasons},
        now=svc.now,
    )
    return proposal


def execute(svc: Services, proposal: Proposal, actor: str) -> Proposal:
    proposal = _lock(svc, proposal)
    if proposal.status == "executed":
        return proposal
    if proposal.status != "approved":
        raise ExecutionError(f"proposal {proposal.id} is {proposal.status}, not approved")
    action = action_of(proposal)
    case = svc.session.get(ClaimCase, action.case_id)
    if (
        proposal.bundle_version
        and case is not None
        and bundle_version(case.bundle) != proposal.bundle_version
    ):
        return _refuse(svc, proposal, actor, "superseded", ["the claim changed after this was proposed"])
    decision = at_execution(action, _context(svc, action, case, proposal.confidence))
    if decision.outcome is Outcome.DENY:
        return _refuse(svc, proposal, actor, "denied", list(decision.reasons))
    if decision.outcome is Outcome.DEFER:
        proposal.retry_at = decision.retry_at  # stays approved; runs then without asking again
        audit.record(
            svc.session,
            actor=actor,
            event="action_deferred",
            entity="proposal",
            entity_id=proposal.id,
            data={"reasons": list(decision.reasons), "retry_at": str(decision.retry_at)},
            now=svc.now,
        )
        return proposal
    proposal.retry_at = None
    try:
        with svc.session.begin_nested():
            result = _run(svc, proposal, action)
    except (ExecutionError, ChannelError, AdapterError, FixError, KeyError) as exc:
        proposal.status, proposal.result = "failed", {"error": str(exc)}
        audit.record(
            svc.session,
            actor=actor,
            event="action_failed",
            entity="proposal",
            entity_id=proposal.id,
            data={"action": proposal.action_type, "error": str(exc)},
            now=svc.now,
        )
        case = svc.session.get(ClaimCase, action.case_id)
        if case is not None and action.type != "escalate":
            case.escalation_reason = f"{action.type} failed: {exc}"
        return proposal
    proposal.status, proposal.executed_at, proposal.result = "executed", svc.now, result
    audit.record(
        svc.session,
        actor=actor,
        event="action_executed",
        entity="proposal",
        entity_id=proposal.id,
        data={"action": proposal.action_type, "result": result},
        now=svc.now,
    )
    return proposal
