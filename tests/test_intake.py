"""Intake and checking through the database: payer gate, findings, fixes, approval, ready."""

from __future__ import annotations

from datetime import timedelta

import pytest
import yaml

from claimmend.approvals import decide
from claimmend.fhir.build import claim_bundle
from claimmend.fhir.parse import parse_claim
from claimmend.intake import IntakeError, check_case, ingest_auth, ingest_claim, ingest_note
from claimmend.models import Proposal
from claimmend.rules.engine import PACKS_DIR, load_pack
from synth.defects import DEFECTS
from tests.conftest import user


def _listed(visits, clinic="family"):
    return [v for v in visits if v.clinic == clinic and v.claim.coverage.payer_license != "DEMO-INS-X"]


def _pending(svc, case, action_type):
    return [
        p
        for p in svc.session.query(Proposal).filter_by(case_id=case.id, action_type=action_type)
        if p.status == "pending"
    ]


def test_clean_claim_is_proposed_ready_and_written_back(svc, visits) -> None:
    visit = _listed(visits)[0]
    case = ingest_claim(svc, claim_bundle(visit.claim), source="t")
    assert case.state == "checked" and case.predicted_reasons == []
    assert case.deadline_at is not None
    ready = _pending(svc, case, "mark_ready")
    assert len(ready) == 1
    decide(svc, ready[0], user(svc, "bea"), approve=True)
    assert case.state == "ready"
    assert (svc.settings.his_staging / f"{case.claim_identifier}.json").exists()


def test_unlisted_payer_is_skipped_without_storing_clinical_data(svc, visits) -> None:
    visit = next(v for v in visits if v.claim.coverage.payer_license == "DEMO-INS-X")
    case = ingest_claim(svc, claim_bundle(visit.claim), source="t")
    ingest_note(svc, visit.note.encounter_id, visit.note.text)
    assert case.state == "skipped_payer" and case.skip_reason
    assert case.bundle == {} and case.original_bundle == {} and case.note_text is None
    assert case.findings == [] and svc.session.query(Proposal).count() == 0


def test_payer_removed_from_list_later_stops_processing(svc, visits) -> None:
    visit = _listed(visits)[1]
    case = ingest_claim(svc, claim_bundle(visit.claim), source="t")
    assert case.state == "checked"
    svc.allow_list.payers = [p for p in svc.allow_list.payers if p.license != case.payer_license]
    changed = visit.claim.model_copy(deep=True)
    changed.items[0].display = "edited in the HIS"
    ingest_claim(svc, claim_bundle(changed), source="t2")
    assert case.state == "skipped_payer"


def test_defect_fix_approval_recheck_then_ready(svc, visits) -> None:
    visit = _listed(visits)[2]
    import random

    broken = DEFECTS["wrong_total"](visit, random.Random(1))
    assert broken is not None
    case = ingest_claim(svc, claim_bundle(broken.claim), source="t")
    assert case.predicted_reasons == ["BE-1-6"] and case.state == "waiting_staff"
    fix = _pending(svc, case, "apply_claim_fix")
    assert len(fix) == 1 and fix[0].value_delta < 0, "recalculating lowers the inflated total"
    decide(svc, fix[0], user(svc, "bea"), approve=True)
    assert fix[0].status == "executed"
    assert case.predicted_reasons == [] and parse_claim(case.bundle).total == visit.claim.total
    ready = _pending(svc, case, "mark_ready")
    decide(svc, ready[0], user(svc, "bea"), approve=True)
    assert case.state == "ready"


def test_followup_found_from_an_earlier_claim_in_the_database(svc, visits) -> None:
    visit = next(v for v in _listed(visits) if v.claim.items[0].code in {"DEMO-CONS-GP", "83600-00-10"})
    first = ingest_claim(svc, claim_bundle(visit.claim), source="t")
    second_claim = visit.claim.model_copy(deep=True)
    second_claim.identifier += "-B"
    second_claim.id += "-b"
    second_claim.encounter.identifier += "-B"
    for item in second_claim.items:
        item.serviced += timedelta(days=5)
    second = ingest_claim(svc, claim_bundle(second_claim), source="t")
    assert first.predicted_reasons == []
    assert "CV-1-9" in second.predicted_reasons
    fix = next(
        p
        for p in _pending(svc, second, "apply_claim_fix")
        if p.payload["fix"]["kind"] == "replace_service_code"
    )
    assert fix.approver_role == "coder", "code changes need the coder"


def test_authorization_arriving_later_is_proposed_as_a_reference(svc, visits) -> None:
    visit = next(v for v in visits if v.auth is not None)
    claim = visit.claim.model_copy(deep=True)
    claim.preauth_refs = []
    case = ingest_claim(svc, claim_bundle(claim), source="t")
    assert "BE-1-4" in case.predicted_reasons and not _pending(svc, case, "apply_claim_fix")
    assert visit.auth is not None
    ingest_auth(svc, visit.auth)
    check_case(svc, case)
    fix = _pending(svc, case, "apply_claim_fix")
    assert [p.payload["fix"]["kind"] for p in fix] == ["add_preauth_ref"]


def test_findings_resolve_when_the_his_sends_a_corrected_claim(svc, visits) -> None:
    visit = _listed(visits)[3]
    claim = visit.claim.model_copy(deep=True)
    claim.patient.occupation = None
    case = ingest_claim(svc, claim_bundle(claim), source="t")
    assert [f.reason_code for f in case.findings if f.status == "open"] == ["SE-1-10"]
    ingest_claim(svc, claim_bundle(visit.claim), source="t2")
    assert all(f.status == "resolved" for f in case.findings)


def test_bad_bundle_is_rejected_and_audited(svc) -> None:
    with pytest.raises(IntakeError):
        ingest_claim(svc, {"resourceType": "Patient"}, source="junk.json")


def test_every_pack_rule_maps_to_a_known_check() -> None:
    for path in PACKS_DIR.glob("*.yaml"):
        pack = load_pack(path.stem)
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert len(pack.rules) == len(raw["rules"])
