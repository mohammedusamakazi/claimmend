"""The guardrail core: policy, grounding, value checks, two-person approval, audit chain."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from claimmend import audit, runtime
from claimmend.approvals import ApprovalError, decide
from claimmend.domain.actions import (
    ApplyClaimFix,
    Autonomy,
    DraftAppeal,
    SendDoctorQuery,
    effective_autonomy,
)
from claimmend.domain.cases import CaseState
from claimmend.domain.policy import Outcome, PolicyContext, evaluate
from claimmend.fixes import (
    RecalculateAmounts,
    SetItemQuantity,
    SetSupportingText,
    SetVitalSign,
    apply_fix,
    claim_total,
)
from claimmend.models import AuditEntry, Message
from claimmend.privacy import mask_payload
from claimmend.proposals import is_grounded, propose
from tests.conftest import NOW, make_case, user

RIYADH_2PM = datetime.fromisoformat("2026-11-20T14:00:00+03:00")


def ctx(**overrides: object) -> PolicyContext:
    base = dict(
        now_local=RIYADH_2PM,
        kill_switch=False,
        payer_allowed=True,
        autonomy=Autonomy.ACT,
        case_state=CaseState.CHECKED,
        clinic_sessions=((9, 12), (16, 20)),
    )
    base.update(overrides)
    return PolicyContext(**base)  # type: ignore[arg-type]


QUERY = SendDoctorQuery(case_id=1, doctor_license="D1", elements=["treatment-plan"])
FIX = ApplyClaimFix(case_id=1, fix=RecalculateAmounts())


def test_unlisted_payer_is_denied_for_every_action() -> None:
    for action in (QUERY, FIX, DraftAppeal(case_id=1, text="x", reason_codes=["CV-1-9"])):
        assert evaluate(action, ctx(payer_allowed=False)).outcome is Outcome.DENY


def test_claim_changes_are_capped_at_suggest() -> None:
    assert effective_autonomy("apply_claim_fix", 2) is Autonomy.SUGGEST
    decision = evaluate(FIX, ctx(autonomy=effective_autonomy("apply_claim_fix", 2)))
    assert decision.outcome is Outcome.APPROVE and decision.approvals_needed == 1


def test_value_increase_needs_two_people() -> None:
    raising = FIX.model_copy(update={"value_delta": Decimal("120.00")})
    decision = evaluate(raising, ctx(autonomy=Autonomy.SUGGEST))
    assert decision.outcome is Outcome.APPROVE
    assert decision.approvals_needed == 2 and decision.approver_role == "owner"


def test_doctor_queries_respect_sessions_quiet_hours_and_daily_cap() -> None:
    assert evaluate(QUERY, ctx()).outcome is Outcome.ALLOW
    in_session = evaluate(QUERY, ctx(now_local=RIYADH_2PM.replace(hour=10)))
    assert in_session.outcome is Outcome.DEFER and in_session.retry_at is not None
    assert in_session.retry_at.hour == 12
    at_night = evaluate(QUERY, ctx(now_local=RIYADH_2PM.replace(hour=23)))
    assert at_night.outcome is Outcome.DEFER and at_night.retry_at.hour == 8  # type: ignore[union-attr]
    capped = evaluate(QUERY, ctx(queries_to_doctor_today=6))
    assert capped.outcome is Outcome.DEFER


def test_shadow_mode_records_only_and_kill_switch_denies() -> None:
    assert evaluate(QUERY, ctx(autonomy=Autonomy.SHADOW)).outcome is Outcome.SHADOW
    assert evaluate(QUERY, ctx(kill_switch=True)).outcome is Outcome.DENY
    assert evaluate(QUERY, ctx(case_state=CaseState.SENT)).outcome is Outcome.DENY


def test_ungrounded_quotes_are_denied() -> None:
    assert evaluate(FIX, ctx(grounded=False)).outcome is Outcome.DENY
    note = "Plan: Paracetamol, fluids and rest."
    good = ApplyClaimFix(
        case_id=1,
        fix=SetSupportingText(category="treatment-plan", text="paracetamol,  fluids and rest"),
    )
    bad = ApplyClaimFix(
        case_id=1, fix=SetSupportingText(category="treatment-plan", text="Antibiotics for 7 days")
    )
    assert is_grounded(good, note)
    assert not is_grounded(bad, note)
    vital = ApplyClaimFix(case_id=1, fix=SetVitalSign(category="pulse", value=Decimal("80")))
    assert not is_grounded(vital, note), "a vital sign must cite the note"


def test_fixes_edit_the_original_bundle_and_report_value_change(svc, visits) -> None:
    case = make_case(svc, visits[0])
    bundle = case.bundle
    unchanged, delta = apply_fix(bundle, RecalculateAmounts())
    assert delta == 0 and unchanged == bundle
    doubled, delta = apply_fix(bundle, SetItemQuantity(sequence=1, quantity=Decimal("2")))
    first = visits[0].claim.items[0]
    assert delta == first.net  # quantity 1 -> 2 doubles the line, tax included
    assert claim_total(doubled) == claim_total(bundle) + first.net
    assert bundle == case.original_bundle, "apply_fix never mutates its input"


def test_single_approval_executes_and_writes_the_draft(svc, visits) -> None:
    visit = next(v for v in visits if v.claim.coverage.payer_license != "DEMO-INS-X")
    case = make_case(svc, visit)
    plan = visit.truth["treatment-plan"]
    assert plan
    proposal = propose(
        svc,
        ApplyClaimFix(case_id=case.id, fix=SetSupportingText(category="treatment-plan", text=plan)),
        key="fix-plan-1",
        source="notes",
        rationale="copy the documented plan",
    )
    assert proposal.status == "pending" and proposal.approvals_needed == 1
    decide(svc, proposal, user(svc, "bea"), approve=True)
    assert proposal.status == "executed", proposal.result
    staged = svc.settings.his_staging / f"{case.claim_identifier}.json"
    assert staged.exists()
    again = propose(
        svc,
        ApplyClaimFix(case_id=case.id, fix=SetSupportingText(category="treatment-plan", text=plan)),
        key="fix-plan-1",
        source="notes",
        rationale="same event processed twice",
    )
    assert again.id == proposal.id, "idempotency key returns the same proposal"


def test_increase_needs_two_different_people_one_owner(svc, visits) -> None:
    visit = next(v for v in visits if v.claim.coverage.payer_license != "DEMO-INS-X")
    case = make_case(svc, visit)
    proposal = propose(
        svc,
        ApplyClaimFix(
            case_id=case.id,
            fix=SetItemQuantity(sequence=1, quantity=Decimal("2")),
            value_delta=Decimal("0"),
        ),
        key="qty-1",
        source="staff",
        rationale="proposer claims no change; intake recomputes it",
    )
    assert proposal.value_delta > 0 and proposal.approvals_needed == 2
    decide(svc, proposal, user(svc, "bea"), approve=True)
    assert proposal.status == "pending"
    with pytest.raises(ApprovalError):
        decide(svc, proposal, user(svc, "bea"), approve=True)
    decide(svc, proposal, user(svc, "ben"), approve=True)
    assert proposal.status == "pending", "two people but no owner"
    decide(svc, proposal, user(svc, "olga"), approve=True)
    assert proposal.status == "executed"
    assert case.total == visit.claim.total + visit.claim.items[0].net


def test_code_changes_need_the_coder_role(svc, visits) -> None:
    from claimmend.fixes import SetDiagnosisType

    case = make_case(svc, next(v for v in visits if v.claim.coverage.payer_license != "DEMO-INS-X"))
    proposal = propose(
        svc,
        ApplyClaimFix(case_id=case.id, fix=SetDiagnosisType(sequence=1, diagnosis_type="principal")),
        key="dx-1",
        source="rules",
        rationale="principal diagnosis",
    )
    assert proposal.approver_role == "coder"
    with pytest.raises(ApprovalError):
        decide(svc, proposal, user(svc, "bea"), approve=True)
    decide(svc, proposal, user(svc, "cody"), approve=True)
    assert proposal.status == "executed"


def test_doctor_query_goes_to_inapp_inbox_without_opt_in(svc, visits) -> None:
    runtime.set_autonomy(svc.session, "send_doctor_query", 2, "user:olga", NOW)
    visit = next(v for v in visits if v.claim.coverage.payer_license != "DEMO-INS-X")
    case = make_case(svc, visit)
    proposal = propose(
        svc,
        SendDoctorQuery(case_id=case.id, doctor_license=case.doctor_license, elements=["treatment-plan"]),
        key="q-1",
        source="notes",
        rationale="plan missing",
    )
    assert proposal.status == "executed", proposal.reasons
    message = svc.session.query(Message).one()
    assert message.channel == "inapp" and case.encounter in message.body
    assert visit.claim.patient.family not in message.body, "queries never name the patient"
    assert case.state == "waiting_doctor"


def test_audit_chain_detects_tampering_and_masks_identifiers(svc, visits) -> None:
    case = make_case(svc, visits[1])
    audit.record(
        svc.session,
        actor="system",
        event="test",
        entity="case",
        entity_id=case.id,
        data={
            "note_text": "secret",
            "phone": "+966512345678",
            "rule_id": "SE-1-8",
            "free": "iqama 2123456789",
        },
        now=NOW,
    )
    audit.record(
        svc.session,
        actor="system",
        event="test2",
        entity="case",
        entity_id=case.id,
        data={},
        now=NOW + timedelta(seconds=1),
    )
    assert audit.verify_chain(svc.session).ok
    first = svc.session.query(AuditEntry).order_by(AuditEntry.id).first()
    assert first is not None
    assert first.data["note_text"] == "<NOTE_TEXT>" and first.data["rule_id"] == "SE-1-8"
    assert "2123456789" not in first.data["free"]
    first.data = {**first.data, "rule_id": "changed"}
    svc.session.flush()
    report = audit.verify_chain(svc.session)
    assert not report.ok and report.first_bad_id == first.id


def test_mask_payload_keeps_business_identifiers() -> None:
    masked = mask_payload(
        {
            "claim_identifier": "REQ-1",
            "reason_code": "CV-1-9",
            "given": ["Sara"],
            "nested": {"email": "a@b.sa", "x": "call 0551234567"},
        }
    )
    assert masked["claim_identifier"] == "REQ-1" and masked["reason_code"] == "CV-1-9"
    assert masked["given"] == ["<GIVEN>"] and masked["nested"]["email"] == "<EMAIL>"
    assert "0551234567" not in masked["nested"]["x"]
