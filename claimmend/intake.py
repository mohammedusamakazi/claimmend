"""Intake and checking: the path every claim takes before a person sees it.

    HIS item -> payer allow-list -> case -> rules -> findings -> proposed fixes -> queue

The payer allow-list runs first. A claim whose payer is not listed is recorded as skipped with
its identifiers only: no clinical data is stored, no rule runs, no model sees it, nothing is
proposed. Everything after that is deterministic; the note reader (claimmend.notes) adds findings
and fixes from the doctor's note on top.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from claimmend import audit, runtime
from claimmend.adapters.base import AdapterError, Inbound
from claimmend.claims import Claim, PastService, PriorAuthorization
from claimmend.domain.actions import ApplyClaimFix, MarkReady
from claimmend.domain.cases import CaseEvent, CaseState
from claimmend.executor import apply_event, supersede_stale
from claimmend.fhir.parse import BundleError, parse_claim
from claimmend.keys import bundle_version
from claimmend.models import ClaimCase, Draft, Finding, LearnedRule, PriorAuth, Proposal
from claimmend.notes.reader import review_note
from claimmend.payers import check_claim
from claimmend.proposals import propose
from claimmend.rules.engine import Hit, RuleContext, RulePack, load_pack, run_rules
from claimmend.services import Services

RIYADH = timedelta(hours=3)
# Cases a new HIS version of the claim may still replace. After it is ready or sent, it may not.
# States in which the draft may be checked again (after a rejection too).
CHECKABLE = {
    CaseState.RECEIVED,
    CaseState.CHECKED,
    CaseState.WAITING_STAFF,
    CaseState.WAITING_DOCTOR,
    CaseState.TRIAGED,
    CaseState.FIX_DRAFTED,
}
_REPLACEABLE = {CaseState.RECEIVED, CaseState.CHECKED, CaseState.WAITING_DOCTOR, CaseState.WAITING_STAFF}
# States in which the first-submission deadline applies.
BEFORE_SENDING = _REPLACEABLE | {CaseState.READY}


class IntakeError(ValueError):
    pass


def _packs(svc: Services) -> list[RulePack]:
    return [load_pack(name) for name in svc.profile.rule_packs]


# ---------------------------------------------------------------- intake


def ingest(svc: Services, item: Inbound) -> ClaimCase | None:
    """Take one item from the HIS. Returns the case it touched; None when it waits for later."""
    if item.kind == "claim":
        return ingest_claim(svc, item.bundle or {}, source=item.key)
    if item.kind == "note":
        return ingest_note(svc, item.encounter or "", item.text or "")
    if item.kind == "response":
        from claimmend.triage import TriageError, ingest_response

        try:
            return ingest_response(svc, item.bundle or {})
        except TriageError as exc:
            raise IntakeError(str(exc)) from exc
    if item.kind == "prior_auth":
        ingest_auth(svc, PriorAuthorization.model_validate(item.bundle or {}))
        return None
    raise IntakeError(f"unknown item kind {item.kind}")


def ingest_claim(svc: Services, bundle: dict[str, Any], source: str = "") -> ClaimCase:
    try:
        claim = parse_claim(bundle)
    except BundleError as exc:
        audit.record(
            svc.session,
            actor="system",
            event="intake_rejected",
            entity="his_item",
            entity_id=source,
            data={"error": str(exc)},
            now=svc.now,
        )
        raise IntakeError(f"{source}: {exc}") from exc

    case = svc.session.execute(
        select(ClaimCase).where(ClaimCase.claim_identifier == claim.identifier)
    ).scalar_one_or_none()
    payer = check_claim(claim, svc.allow_list)
    if not payer.allowed:
        return _skip(svc, case, claim, payer.reason, payer.list_version)

    if case is None:
        case = ClaimCase(
            claim_identifier=claim.identifier,
            use=claim.use,
            encounter=claim.encounter.identifier,
            patient_ref=claim.patient.id,
            payer_license=payer.payer_license,  # the licence the allow-list matched (payor or insurer)
            doctor_license=claim.practitioner.license,
            service_date=claim.service_date(),
            state=CaseState.RECEIVED.value,
            original_bundle=bundle,
            bundle=bundle,
            total=claim.total,
            created_at=svc.now,
        )
        svc.session.add(case)
        svc.session.flush()
        audit.record(
            svc.session,
            actor="system",
            event="case_received",
            entity="case",
            entity_id=case.id,
            data={
                "claim_identifier": claim.identifier,
                "payer": payer.payer_license,
                "list_version": payer.list_version,
                "source": source,
            },
            now=svc.now,
        )
    elif CaseState(case.state) in _REPLACEABLE and bundle_version(bundle) != bundle_version(
        case.original_bundle
    ):
        case.original_bundle = bundle
        case.bundle = bundle
        case.total = claim.total
        case.payer_license = payer.payer_license
        audit.record(
            svc.session,
            actor="system",
            event="case_updated_from_his",
            entity="case",
            entity_id=case.id,
            data={"source": source},
            now=svc.now,
        )
    else:
        return case
    check_case(svc, case)
    return case


def _skip(svc: Services, case: ClaimCase | None, claim: Claim, reason: str, version: int) -> ClaimCase:
    """Record only that the claim exists and why it was skipped. No clinical data is kept."""
    if case is None:
        case = ClaimCase(
            claim_identifier=claim.identifier,
            use=claim.use,
            encounter=claim.encounter.identifier,
            patient_ref="",
            payer_license=claim.coverage.payer_license or claim.insurer.license,
            doctor_license="",
            service_date=claim.service_date(),
            state=CaseState.RECEIVED.value,
            original_bundle={},
            bundle={},
            total=Decimal("0"),
            created_at=svc.now,
        )
        svc.session.add(case)
        svc.session.flush()
    if case.state != CaseState.SKIPPED_PAYER.value:
        _forget_clinical_data(svc, case)
        case.skip_reason = reason
        if not apply_event(svc, case, CaseEvent.PAYER_NOT_LISTED, "system"):
            case.state = CaseState.SKIPPED_PAYER.value  # payer removed from the list later
        audit.record(
            svc.session,
            actor="system",
            event="payer_skipped",
            entity="case",
            entity_id=case.id,
            data={
                "claim_identifier": claim.identifier,
                "payer": case.payer_license,
                "reason": reason,
                "list_version": version,
            },
            now=svc.now,
        )
    return case


def _forget_clinical_data(svc: Services, case: ClaimCase) -> None:
    """A case whose payer left the allow-list keeps identifiers only, as if it had been skipped at intake."""
    case.patient_ref, case.doctor_license = "", ""
    case.original_bundle, case.bundle, case.note_text = {}, {}, None
    case.total = Decimal("0")
    for finding in case.findings:
        if finding.status == "open":
            finding.status = "dismissed"
    for proposal in svc.session.execute(
        select(Proposal).where(
            Proposal.case_id == case.id, Proposal.status.in_(["pending", "deferred", "approved"])
        )
    ).scalars():
        proposal.status = "cancelled"
        proposal.result = {"reason": "payer removed from the allow-list"}
    for draft in svc.session.execute(select(Draft).where(Draft.case_id == case.id)).scalars():
        svc.session.delete(draft)


def ingest_note(svc: Services, encounter: str, text: str) -> ClaimCase | None:
    """Store the note on every case for the encounter (a prior authorization and its claim share one)."""
    cases = (
        svc.session.execute(
            select(ClaimCase).where(ClaimCase.encounter == encounter).order_by(ClaimCase.id.desc())
        )
        .scalars()
        .all()
    )
    if not cases:
        return None  # the claim has not arrived yet; the adapter keeps the note and retries
    for case in cases:
        _store_note(svc, case, text)
    return cases[0]


def _store_note(svc: Services, case: ClaimCase, text: str) -> None:
    if case.state == CaseState.SKIPPED_PAYER.value:
        return  # never stored, never read
    if case.note_text == text:
        return
    case.note_text = text
    audit.record(
        svc.session,
        actor="system",
        event="note_received",
        entity="case",
        entity_id=case.id,
        data={"characters": len(text)},
        now=svc.now,
    )
    if case.state == CaseState.WAITING_DOCTOR.value:
        apply_event(svc, case, CaseEvent.NOTE_UPDATED, "system")
    if case.state in {CaseState.CHECKED.value, CaseState.WAITING_STAFF.value}:
        check_case(svc, case)


def ingest_auth(svc: Services, auth: PriorAuthorization) -> None:
    if svc.allow_list.find(auth.payer_license) is None:
        return
    row = svc.session.execute(select(PriorAuth).where(PriorAuth.ref == auth.ref)).scalar_one_or_none()
    row = row or PriorAuth(ref=auth.ref)
    row.patient_ref, row.payer_license = auth.patient_id, auth.payer_license
    row.services = {k: str(v) for k, v in auth.services.items()}
    row.start, row.end = auth.start, auth.end
    svc.session.add(row)
    svc.session.flush()


# ---------------------------------------------------------------- checking


def _history(svc: Services, case: ClaimCase) -> list[PastService]:
    others = svc.session.execute(
        select(ClaimCase).where(
            ClaimCase.patient_ref == case.patient_ref,
            ClaimCase.payer_license == case.payer_license,
            ClaimCase.id != case.id,
            ClaimCase.state != CaseState.SKIPPED_PAYER.value,
        )
    ).scalars()
    history = []
    for other in others:
        try:
            claim = parse_claim(other.bundle)
        except BundleError:
            continue
        history += [
            PastService(
                claim_identifier=claim.identifier,
                patient_id=claim.patient.id,
                payer_license=claim.coverage.payer_license,
                code=i.code,
                serviced=i.serviced,
                specialty=claim.practitioner.specialty,
                practitioner_license=claim.practitioner.license,
            )
            for i in claim.items
        ]
    return history


def _auths(svc: Services, case: ClaimCase) -> list[PriorAuthorization]:
    rows = svc.session.execute(select(PriorAuth).where(PriorAuth.patient_ref == case.patient_ref)).scalars()
    return [
        PriorAuthorization(
            ref=r.ref,
            patient_id=r.patient_ref,
            payer_license=r.payer_license,
            services={k: Decimal(str(v)) for k, v in r.services.items()},
            start=r.start,
            end=r.end,
        )
        for r in rows
    ]


def learned_params(svc: Services, payer_license: str) -> dict[str, dict[str, Any]]:
    """The owner-approved version of each learned rule, even while a wider version awaits a decision."""
    rows = svc.session.execute(
        select(LearnedRule).where(
            LearnedRule.payer_license == payer_license, LearnedRule.approved_definition.is_not(None)
        )
    ).scalars()
    return {r.rule_id: dict((r.approved_definition or {}).get("params", {})) for r in rows}


def run_checks(
    svc: Services,
    claim: Claim,
    history: list[PastService],
    auths: list[PriorAuthorization],
    learned: dict[str, dict[str, Any]] | None = None,
) -> list[Hit]:
    ctx = RuleContext(
        claim=claim,
        codes=svc.codes,
        overlay=svc.profile.overlay(claim.coverage.payer_license),
        history=history,
        auths=auths,
        submit_date=(svc.now + RIYADH).date(),
    )
    return run_rules(_packs(svc), ctx, learned)


def _sync_findings(svc: Services, case: ClaimCase, hits: list[Hit]) -> dict[tuple[str, int | None], Finding]:
    """Keep one open finding per (rule, line). Hits that disappeared are resolved."""
    current: dict[tuple[str, int | None], Finding] = {
        (f.rule_id, f.item_sequence): f for f in case.findings if f.source == "rule" and f.status == "open"
    }
    seen: dict[tuple[str, int | None], Finding] = {}
    for hit in hits:
        key = (hit.rule_id, hit.item_sequence)
        finding = current.get(key)
        if finding is None:
            finding = Finding(
                case_id=case.id,
                source="rule",
                rule_id=hit.rule_id,
                reason_code=hit.reason_code,
                severity=hit.severity,
                message=hit.message,
                item_sequence=hit.item_sequence,
                evidence=hit.evidence,
                created_at=svc.now,
            )
            svc.session.add(finding)
            case.findings.append(finding)
        else:
            finding.message, finding.evidence = hit.message, hit.evidence
        seen[key] = finding
    for key, finding in current.items():
        if key not in seen:
            finding.status = "resolved"
    svc.session.flush()
    return seen


def check_case(svc: Services, case: ClaimCase) -> list[Finding]:
    """Run every rule on the current draft, update findings, propose fixes, move the case on."""
    if CaseState(case.state) not in CHECKABLE:
        return []
    claim = parse_claim(case.bundle)
    hits = run_checks(
        svc, claim, _history(svc, case), _auths(svc, case), learned_params(svc, case.payer_license)
    )
    findings = _sync_findings(svc, case, hits)
    blocking = [h for h in hits if h.severity == "block"]
    case.predicted_reasons = sorted({h.reason_code for h in blocking})
    case.checked_at = svc.now
    if CaseState(case.state) in BEFORE_SENDING:
        # After a response the deadline is the resubmission deadline, set by triage; keep it.
        overlay = svc.profile.overlay(case.payer_license)
        deadline_day = case.service_date + timedelta(days=overlay.submission_days)
        case.deadline_at = datetime.combine(deadline_day, time(0), tzinfo=UTC) - RIYADH
    audit.record(
        svc.session,
        actor="system",
        event="case_checked",
        entity="case",
        entity_id=case.id,
        data={"rules": len(hits), "blocking": case.predicted_reasons},
        now=svc.now,
    )
    apply_event(svc, case, CaseEvent.CHECKED, "system")

    supersede_stale(svc, case)  # changes proposed on an older version of the claim are replaced
    version = bundle_version(case.bundle)
    for hit in hits:
        if hit.fix is None:
            continue
        finding = findings[(hit.rule_id, hit.item_sequence)]
        propose(
            svc,
            ApplyClaimFix(case_id=case.id, fix=hit.fix, finding_ids=[finding.id]),
            key=f"fix:{case.id}:{hit.rule_id}:{hit.item_sequence}:{version}",
            source="rules",
            rationale=f"{hit.reason_code}: {hit.message}. {hit.fix_hint}".strip(),
        )

    review_note(svc, case, claim, hits)  # fixes from the note, and doctor queries for what is not there
    open_blocks = [f for f in case.findings if f.status == "open" and f.severity == "block"]
    if not open_blocks:
        _propose_ready(svc, case, version)
    elif case.state == CaseState.CHECKED.value and not _waiting_on_doctor(svc, case):
        apply_event(svc, case, CaseEvent.NEEDS_STAFF, "system")
    return [f for f in case.findings if f.status == "open"]


def _waiting_on_doctor(svc: Services, case: ClaimCase) -> bool:
    return case.state == CaseState.WAITING_DOCTOR.value


def _propose_ready(svc: Services, case: ClaimCase, version: str) -> None:
    if case.state not in {
        CaseState.CHECKED.value,
        CaseState.WAITING_STAFF.value,
        CaseState.FIX_DRAFTED.value,
    }:
        return
    pending = svc.session.execute(
        select(Proposal.id).where(
            Proposal.case_id == case.id, Proposal.action_type == "mark_ready", Proposal.status == "pending"
        )
    ).first()
    if pending:
        return
    propose(
        svc,
        MarkReady(case_id=case.id),
        key=f"ready:{case.id}:{version}",
        source="rules",
        rationale="No blocking findings; the draft is ready to send from the HIS.",
    )


# ---------------------------------------------------------------- HIS poll and jobs


def poll_his(svc: Services) -> dict[str, int]:
    """Read what the HIS exported since the last poll.

    Each item is stored and committed on its own, and only then acknowledged (a file moves to
    `.done/`), so a failure later in the batch never loses an item that was already acknowledged.
    """
    if svc.his is None:
        raise IntakeError("no HIS adapter configured")
    cursor_key = f"his_cursor:{svc.his.name}"
    if hasattr(svc.his, "cursor"):
        stored = runtime.setting(svc.session, cursor_key)
        svc.his.cursor = stored.get("value") if stored else None
    try:
        items = svc.his.fetch()
    except AdapterError as exc:
        raise IntakeError(str(exc)) from exc
    done = waiting = failed = 0
    for item in items:
        try:
            with svc.session.begin_nested():
                result = ingest(svc, item)
        except Exception as exc:  # one bad item never stops the rest; it is recorded and kept
            failed += 1
            audit.record(
                svc.session,
                actor="system",
                event="intake_failed",
                entity="his_item",
                entity_id=item.key,
                data={"error": f"{type(exc).__name__}: {str(exc)[:300]}"},
                now=svc.now,
            )
            svc.session.commit()
            continue
        if result is None and item.kind == "note":
            waiting += 1  # its claim has not arrived yet; read again next time
            continue
        svc.session.commit()  # stored for good before the source is acknowledged
        svc.his.ack(item)
        done += 1
    if hasattr(svc.his, "next_cursor"):
        runtime.put_setting(svc.session, cursor_key, {"value": svc.his.next_cursor()})
        svc.session.commit()
    return {"read": len(items), "processed": done, "waiting": waiting, "failed": failed}


def run_job(svc: Services, kind: str, payload: dict[str, Any]) -> None:
    if kind == "check_case":
        case = svc.session.get(ClaimCase, int(payload["case_id"]))
        if case is not None:
            check_case(svc, case)
        return
    raise IntakeError(f"unknown job kind {kind}")
