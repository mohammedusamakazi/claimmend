"""The simulated insurers (the referee) and the owner's report."""

from __future__ import annotations

from datetime import timedelta

from claimmend.codes import load_codes
from claimmend.fhir.build import claim_bundle
from claimmend.intake import ingest_claim
from claimmend.reports import summary
from simulator.insurer import SimulatedInsurer
from synth.defects import DEFECTS
from synth.visits import Visit


def _listed(visits, payer):
    return [v for v in visits if v.claim.coverage.payer_license == payer]


def _later(visit: Visit, days: int):
    claim = visit.claim.model_copy(deep=True)
    claim.identifier += "-L"
    claim.items = [claim.items[0]]
    claim.items[0].serviced += timedelta(days=days)
    claim.total = claim.expected_total()
    return claim


def test_clean_claims_are_paid(visits) -> None:
    codes = load_codes()
    payers = {p: SimulatedInsurer(p, codes) for p in ("DEMO-INS-A", "DEMO-INS-B", "DEMO-INS-C")}
    for visit in visits:
        payer = visit.claim.coverage.payer_license
        if payer not in payers:
            continue
        if visit.auth:
            payers[payer].authorize(visit.auth)
        response = payers[payer].adjudicate(visit.claim, visit.claim.service_date() + timedelta(days=1))
        assert set(response.reason_codes()) <= {"MN-1-1", "CV-1-8", "BE-1-4"}, (
            visit.claim.id,
            response.reason_codes(),
        )


def test_hidden_followup_window_is_applied(visits) -> None:
    visit = next(
        v for v in _listed(visits, "DEMO-INS-A") if v.claim.items[0].code in {"DEMO-CONS-GP", "83600-00-10"}
    )
    insurer = SimulatedInsurer("DEMO-INS-A", load_codes())
    insurer.remember(visit.claim)
    assert (
        "CV-1-9"
        in insurer.adjudicate(
            _later(visit, 18), visit.claim.service_date() + timedelta(days=19)
        ).reason_codes()
    )
    assert (
        "CV-1-9"
        not in insurer.adjudicate(
            _later(visit, 22), visit.claim.service_date() + timedelta(days=23)
        ).reason_codes()
    )


def test_documentation_defects_are_rejected(visits) -> None:
    import random

    visit = _listed(visits, "DEMO-INS-B")[0]
    case = DEFECTS["missing_treatment-plan_in_note"](visit, random.Random(1))
    assert case is not None
    insurer = SimulatedInsurer("DEMO-INS-B", load_codes())
    assert "SE-1-8" in insurer.adjudicate(case.claim, case.claim.service_date()).reason_codes()


def test_report_counts_skipped_payers_only_as_a_number(svc, visits) -> None:
    for visit in visits[:12]:
        ingest_claim(svc, claim_bundle(visit.claim), source="t")
    report = summary(svc.session, svc.profile, svc.now + timedelta(days=1))
    skipped = sum(1 for v in visits[:12] if v.claim.coverage.payer_license == "DEMO-INS-X")
    assert report["skipped_payer"] == skipped and report["claims"] == 12 - skipped
    assert "DEMO-INS-X" not in report["by_payer"]
