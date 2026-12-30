"""Regression tests for defects found in the project review: intake, responses, adapters, executor."""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from claimmend.adapters.csv_pdf import CsvPdfAdapter, claim_to_rows, write_csv
from claimmend.adapters.fhir_rest import FhirRestAdapter
from claimmend.adapters.folder import FolderAdapter
from claimmend.claims import ClaimResponse
from claimmend.domain.actions import ApplyClaimFix, SendDoctorQuery
from claimmend.domain.cases import CaseEvent
from claimmend.executor import _doctor_channel, apply_event, execute
from claimmend.fhir.build import claim_bundle, claim_response_bundle
from claimmend.fixes import SetOccupation, SetVitalSign
from claimmend.intake import ingest_claim, ingest_note
from claimmend.models import Doctor, Finding, Proposal
from claimmend.payers import PayerAllowList
from claimmend.proposals import is_grounded
from claimmend.triage import ingest_response
from tests.conftest import make_case


def _listed(visits, clinic="family"):
    return [v for v in visits if v.clinic == clinic and v.claim.coverage.payer_license != "DEMO-INS-X"]


def _response(claim, outcome, items=(), errors=(), rid="r"):
    return ClaimResponse(
        id=f"{rid}-{claim.id}",
        claim_identifier=claim.identifier,
        insurer_license=claim.insurer.license,
        created=claim.created + timedelta(days=5),
        outcome=outcome,
        items=list(items),
        errors=list(errors),
    )


# ---------------------------------------------------------------- intake


def test_case_keeps_the_payer_the_allow_list_matched(svc, visits) -> None:
    """Safeguard: the case records the licence the allow-list matched, payor or insurer."""
    claim = _listed(visits)[0].claim.model_copy(deep=True)
    claim.coverage.payer_license = ""  # only Claim.insurer names the payer
    case = ingest_claim(svc, claim_bundle(claim), source="t")
    assert case.state != "skipped_payer"
    assert case.payer_license == claim.insurer.license
    denied = svc.session.query(Proposal).filter_by(case_id=case.id, status="denied").all()
    assert not any("allow-list" in json.dumps(p.reasons) for p in denied)


def test_removing_a_payer_forgets_the_clinical_data(svc, visits) -> None:
    visit = _listed(visits)[0]
    case = ingest_claim(svc, claim_bundle(visit.claim), source="t")
    case.note_text = visit.note.text
    svc.session.add(
        Proposal(
            case_id=case.id,
            action_type="mark_ready",
            payload={},
            source="rules",
            outcome="needs_approval",
            status="pending",
            idempotency_key="k-forget",
        )
    )
    svc.session.flush()
    svc.allow_list = PayerAllowList(version=2, country="SA", payers=[])
    again = visit.claim.model_copy(deep=True)
    again.created += timedelta(minutes=5)  # the HIS sends the claim again
    case = ingest_claim(svc, claim_bundle(again), source="t")
    assert case.state == "skipped_payer"
    assert case.bundle == {} and case.original_bundle == {} and case.note_text is None
    assert case.patient_ref == "" and case.total == 0
    statuses = {p.status for p in svc.session.query(Proposal).filter_by(case_id=case.id)}
    assert statuses <= {"cancelled", "denied", "executed", "rejected", "shadowed", "failed"}
    assert not svc.session.query(Finding).filter_by(case_id=case.id, status="open").all()


def test_note_goes_to_every_case_of_the_encounter(svc, visits) -> None:
    visit = _listed(visits)[0]
    auth = visit.claim.model_copy(deep=True)
    auth.identifier += "-PA"
    auth.use = "preauthorization"
    first = ingest_claim(svc, claim_bundle(auth), source="t")
    second = ingest_claim(svc, claim_bundle(visit.claim), source="t")
    ingest_note(svc, visit.claim.encounter.identifier, visit.note.text)
    assert first.note_text == visit.note.text and second.note_text == visit.note.text


# ---------------------------------------------------------------- responses


def _sent(svc, visit, state="ready"):
    case = ingest_claim(svc, claim_bundle(visit.claim), source="t")
    case.state = state
    if state == "ready":
        apply_event(svc, case, CaseEvent.SENT_BY_STAFF, "t")
    return case


def test_resubmission_deadline_survives_triage(svc, visits) -> None:
    visit = _listed(visits)[1]
    case = _sent(svc, visit)
    response = _response(visit.claim, "rejected", errors=["BV-00027"])
    ingest_response(svc, claim_response_bundle(response, visit.claim))
    overlay = svc.profile.overlay(case.payer_license)
    assert case.deadline_at == response.created + timedelta(days=overlay.resubmission_days)


def test_pended_response_leaves_the_case_sent(svc, visits) -> None:
    visit = _listed(visits)[2]
    case = _sent(svc, visit)
    ingest_response(svc, claim_response_bundle(_response(visit.claim, "pended"), visit.claim))
    assert case.state == "sent"


def test_whole_claim_rejection_without_items_is_triaged(svc, visits) -> None:
    visit = _listed(visits)[3]
    case = _sent(svc, visit)
    ingest_response(svc, claim_response_bundle(_response(visit.claim, "rejected"), visit.claim))
    assert case.state in {"triaged", "fix_drafted", "closed"}


def test_response_for_a_claim_never_marked_sent_moves_it_on(svc, visits) -> None:
    visit = _listed(visits)[4]
    case = _sent(svc, visit, state="waiting_staff")
    ingest_response(svc, claim_response_bundle(_response(visit.claim, "approved"), visit.claim))
    assert case.state == "approved"


# ---------------------------------------------------------------- executor and grounding


def test_unconfigured_channels_fall_back_to_in_app(svc) -> None:
    doctor = Doctor(license="DR-1", name="X", language="en", email="x@example.org", phone="+966500000000")
    doctor.opted_in = True
    assert _doctor_channel(svc, doctor) == ("inapp", "DR-1")


def test_arabic_decimal_vital_is_grounded() -> None:
    action = ApplyClaimFix(
        case_id=1,
        fix=SetVitalSign(category="temperature", value=Decimal("37.5")),
        evidence=["الحرارة: ٣٧٫٥"],
    )
    assert is_grounded(action, "العلامات الحيوية: الحرارة: ٣٧٫٥")


class _ClaimOnlyHis(FolderAdapter):
    claim_only = True

    def write_draft(self, claim_identifier, bundle, idempotency_key):  # noqa: ANN001, ANN201
        raise AssertionError("a patient change must not be reported as written to a claim-only HIS")


def test_patient_fix_on_a_claim_only_his_becomes_a_staff_task(svc, visits) -> None:
    case = make_case(svc, _listed(visits)[5])
    svc.his = _ClaimOnlyHis(svc.settings.his_inbox, svc.settings.his_staging)
    proposal = Proposal(
        case_id=case.id,
        action_type="apply_claim_fix",
        payload=ApplyClaimFix(case_id=case.id, fix=SetOccupation(occupation="teacher")).model_dump(
            mode="json"
        ),
        source="rules",
        outcome="needs_approval",
        status="approved",
        idempotency_key="k-occupation",
    )
    svc.session.add(proposal)
    svc.session.flush()
    execute(svc, proposal, "user:bea")
    assert proposal.status == "executed"
    assert proposal.result["draft"] is None and "occupation" in proposal.result["his_task"]


def test_send_query_in_app_without_channels(svc, visits) -> None:
    case = make_case(svc, _listed(visits)[6])
    doctor = svc.session.query(Doctor).filter_by(license=case.doctor_license).one()
    doctor.email, doctor.opted_in = "dr@example.org", True
    action = SendDoctorQuery(case_id=case.id, doctor_license=case.doctor_license, elements=["treatment-plan"])
    proposal = Proposal(
        case_id=case.id,
        action_type="send_doctor_query",
        payload=action.model_dump(mode="json"),
        source="notes",
        outcome="allowed",
        status="approved",
        idempotency_key="k-query",
    )
    svc.session.add(proposal)
    svc.session.flush()
    execute(svc, proposal, "user:bea")
    assert proposal.status == "executed" and proposal.result.get("channel") == "inapp"


# ---------------------------------------------------------------- adapters


def test_one_bad_file_does_not_stop_intake(tmp_path: Path, visits) -> None:
    outbox = tmp_path / "outbox"
    (outbox / "claims").mkdir(parents=True)
    (outbox / "claims" / "a-broken.json").write_text('{"resourceType": "Bun', encoding="utf-8")
    good = json.dumps(claim_bundle(visits[0].claim))
    (outbox / "claims" / "b-good.json").write_text(good, encoding="utf-8")
    adapter = FolderAdapter(outbox, tmp_path / "staging")
    items = adapter.fetch()
    assert [i.key for i in items] == ["claims/b-good.json"]
    assert adapter.unreadable == ["claims/a-broken.json"]


def test_csv_file_moves_only_when_every_claim_is_done(tmp_path: Path, visits) -> None:
    outbox = tmp_path / "outbox"
    (outbox / "claims").mkdir(parents=True)
    write_csv([r for v in visits[:2] for r in claim_to_rows(v.claim)], outbox / "claims" / "export.csv")
    adapter = CsvPdfAdapter(outbox, tmp_path / "staging", tmp_path)
    first, second = adapter.fetch()
    adapter.ack(first)
    assert (outbox / "claims" / "export.csv").exists(), "the second claim has not been processed"
    adapter.ack(second)
    assert not (outbox / "claims" / "export.csv").exists()
    assert (outbox / "claims" / ".done" / "export.csv").exists()


def test_fhir_reads_only_visit_notes(tmp_path: Path) -> None:
    adapter = FhirRestAdapter("http://his.test", "", tmp_path, note_types=frozenset({"11506-3"}))

    def doc(code: str | None) -> dict:
        return {"type": {"coding": [{"code": code}]}} if code else {}

    assert adapter._is_visit_note(doc("11506-3"))
    assert adapter._is_visit_note(doc(None)), "untyped documents are read"
    assert not adapter._is_visit_note(doc("11502-2")), "a laboratory report is not the visit note"
