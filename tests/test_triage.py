"""Rejection triage: routes per reason, drafts, write-offs, and rules learned from missed rejections."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from claimmend.approvals import decide
from claimmend.claims import Claim, ClaimOutcome, ClaimResponse
from claimmend.domain.cases import CaseEvent
from claimmend.executor import apply_event
from claimmend.fhir.build import claim_bundle, claim_response_bundle
from claimmend.intake import ingest_claim
from claimmend.models import Draft, LearnedRule, Proposal
from claimmend.triage import decide_learned, ingest_response
from tests.conftest import user


def _listed(visits, clinic="family"):
    return [v for v in visits if v.clinic == clinic and v.claim.coverage.payer_license != "DEMO-INS-X"]


def _sent(svc, claim: Claim, note: str | None = None):
    case = ingest_claim(svc, claim_bundle(claim), source="t")
    case.note_text = note
    case.state = "ready"
    apply_event(svc, case, CaseEvent.SENT_BY_STAFF, "user:bea")
    case.sent_at = svc.now
    return case


def _respond(svc, claim: Claim, reasons: dict[int, str], rid: str = "r1"):
    items = [
        ClaimOutcome(
            item_sequence=i.sequence,
            outcome="rejected" if i.sequence in reasons else "approved",
            reasons=[reasons[i.sequence]] if i.sequence in reasons else [],
            eligible=i.net,
            benefit=Decimal(0) if i.sequence in reasons else i.net,
        )
        for i in claim.items
    ]
    outcome = "rejected" if len(reasons) == len(claim.items) else "partial" if reasons else "approved"
    response = ClaimResponse(
        id=f"{rid}-{claim.id}",
        claim_identifier=claim.identifier,
        insurer_license=claim.insurer.license,
        created=claim.created + timedelta(days=3),
        outcome=outcome,
        items=items,
    )  # type: ignore[arg-type]
    return ingest_response(svc, claim_response_bundle(response, claim))


def _pending(svc, case, action):
    return [
        p
        for p in svc.session.query(Proposal).filter_by(case_id=case.id, action_type=action, status="pending")
    ]


def _second_visit(claim: Claim, days: int, suffix: str) -> Claim:
    second = claim.model_copy(deep=True)
    second.identifier += suffix
    second.id += suffix.lower()
    second.encounter.identifier += suffix
    second.created += timedelta(days=days)
    for item in second.items:
        item.serviced += timedelta(days=days)
    return second


def test_approved_response_closes_the_loop(svc, visits) -> None:
    visit = _listed(visits)[0]
    case = _sent(svc, visit.claim)
    _respond(svc, visit.claim, {})
    assert case.state == "approved" and case.paid == sum(i.net for i in visit.claim.items)


def test_followup_rejection_gets_the_code_fix_then_resubmits(svc, visits) -> None:
    visit = next(v for v in _listed(visits) if v.claim.items[0].code in {"DEMO-CONS-GP", "83600-00-10"})
    _sent(svc, visit.claim)
    second = _second_visit(visit.claim, 6, "-B")
    case = ingest_claim(svc, claim_bundle(second), source="t")
    case.state = "ready"
    apply_event(svc, case, CaseEvent.SENT_BY_STAFF, "user:bea")  # sent although the rules flagged it
    _respond(svc, second, {1: "CV-1-9"})
    assert case.state == "fix_drafted"
    fix = next(
        p
        for p in _pending(svc, case, "apply_claim_fix")
        if p.payload["fix"]["kind"] == "replace_service_code"
    )
    decide(svc, fix, user(svc, "cody"), approve=True)
    ready = _pending(svc, case, "mark_ready")
    decide(svc, ready[0], user(svc, "bea"), approve=True)
    assert case.state == "ready"


def test_missing_plan_rejection_is_fixed_from_the_note(svc, visits) -> None:
    visit = _listed(visits)[1]
    claim = visit.claim.model_copy(deep=True)
    claim.supporting_info = [i for i in claim.supporting_info if i.category != "treatment-plan"]
    case = _sent(svc, claim, visit.note.text)
    _respond(svc, claim, {1: "SE-1-8"})
    fixes = [p for p in _pending(svc, case, "apply_claim_fix") if p.source == "notes"]
    assert [p.payload["fix"]["text"] for p in fixes] == [visit.truth["treatment-plan"]]


def test_frequency_rejection_drafts_an_appeal_quoting_the_note(svc, visits) -> None:
    visit = _listed(visits)[2]
    case = _sent(svc, visit.claim, visit.note.text)
    _respond(svc, visit.claim, {1: "CV-3-2"})
    draft = svc.session.query(Draft).filter_by(case_id=case.id).one()
    assert draft.kind == "appeal" and draft.reason_codes == ["CV-3-2"]
    assert visit.truth["physical-examination"] in draft.text and draft.evidence
    assert case.state == "fix_drafted"


def test_expired_time_limit_proposes_a_write_off_for_approval(svc, visits) -> None:
    visit = _listed(visits)[3]
    case = _sent(svc, visit.claim)
    _respond(svc, visit.claim, {1: "AD-2-5"})
    write_offs = _pending(svc, case, "write_off")
    assert len(write_offs) == 1 and "AD-2-5" in write_offs[0].payload["reason"]
    decide(svc, write_offs[0], user(svc, "bea"), approve=True)
    assert case.state == "closed"


def test_unknown_reason_goes_to_a_person(svc, visits) -> None:
    visit = _listed(visits)[4]
    case = _sent(svc, visit.claim)
    _respond(svc, visit.claim, {1: "BE-1-9"})
    assert case.escalation_reason and "BE-1-9" in case.escalation_reason


def test_same_response_twice_is_read_once(svc, visits) -> None:
    visit = _listed(visits)[5]
    case = _sent(svc, visit.claim)
    _respond(svc, visit.claim, {1: "AD-2-5"})
    _respond(svc, visit.claim, {1: "AD-2-5"})
    assert len(_pending(svc, case, "write_off")) == 1


def test_repeated_missed_followups_become_a_learned_rule(svc, visits) -> None:
    """The insurer applies a 21-day follow-up period; the contract on file says 14."""
    candidates = [
        v
        for v in _listed(visits)
        if v.claim.items[0].code in {"DEMO-CONS-GP", "83600-00-10"}
        and v.claim.coverage.payer_license == "DEMO-INS-A"
    ][:3]
    assert len(candidates) == 3
    for n, visit in enumerate(candidates[:2]):
        _sent(svc, visit.claim)
        later = _second_visit(visit.claim, 18, f"-L{n}")
        case = ingest_claim(svc, claim_bundle(later), source="t")
        assert "CV-1-9" not in case.predicted_reasons, "18 days is outside the 14 on file"
        case.state = "ready"
        apply_event(svc, case, CaseEvent.SENT_BY_STAFF, "user:bea")
        _respond(svc, later, {1: "CV-1-9"}, rid=f"r{n}")
    rule = svc.session.query(LearnedRule).one()
    assert rule.status == "proposed" and rule.definition["params"]["days"] == 18
    decide_learned(svc, rule, True, "user:olga", None)

    third = candidates[2]
    _sent(svc, third.claim)
    case = ingest_claim(svc, claim_bundle(_second_visit(third.claim, 17, "-N")), source="t")
    assert "CV-1-9" in case.predicted_reasons, "the approved rule now catches it before sending"
