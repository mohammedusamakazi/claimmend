"""Triage evals: for each rejected claim, is ClaimMend's next step the right one?

Each defective synthetic claim is sent, rejected by the insurer with the reason its defect causes,
and triaged. The next step is compared with the expected one:
  fix       - a claim fix or a doctor query is waiting for approval
  appeal    - an appeal draft quoting the note exists
  write_off - a write-off is waiting for approval
  person    - handed to staff (an escalation, or an open finding with nothing proposed)
A write-off for a rejection that can be fixed is the worst error and is gated at zero.

The model is replaced by a stub that finds nothing in free text: the synthetic notes are labelled,
so the deterministic reader does the reading, and the doctor is asked only after the model looked.
"""

from __future__ import annotations

import random
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from claimmend.ai import ModelRequest, ModelResult
from claimmend.claims import Claim, ClaimOutcome, ClaimResponse, PastService
from claimmend.domain.cases import CaseEvent
from claimmend.executor import apply_event
from claimmend.fhir.build import claim_bundle, claim_response_bundle
from claimmend.intake import ingest_auth, ingest_claim
from claimmend.models import ClaimCase, Draft, Proposal
from claimmend.triage import ingest_response
from evals.harness import eval_services
from synth.defects import Case, inject_all
from synth.visits import generate

EXPECTED: dict[str, str] = {
    "missing_vitals": "fix",
    "missing_investigation": "person",
    "no_principal_diagnosis": "fix",
    "missing_quantity": "fix",
    "missing_occupation": "person",
    "service_before_coverage": "person",
    "duplicate_line": "person",
    "billed_twice": "person",
    "late_submission": "write_off",
    "auth_expired": "person",
    "birth_after_service": "person",
    "deceased_before_service": "person",
    "diagnosis_wrong_gender": "person",
    "diagnosis_wrong_age": "person",
    "service_wrong_gender": "person",
    "service_wrong_age": "person",
    "preauth_not_referenced": "fix",
    "preauth_never_requested": "person",
    "above_authorized_quantity": "fix",
    "wrong_net": "fix",
    "wrong_total": "fix",
    "consultation_in_followup_period": "fix",
    "too_frequent": "appeal",
    "missing_chief-complaint_in_note": "person",  # the complaint needs a code chosen in the HIS
    "missing_chief-complaint_not_documented": "fix",
}
FIXABLE_STEPS = {"fix", "appeal", "person"}


class FindsNothing:
    """A model that finds nothing in free text (see the module docstring)."""

    name = "stub"

    def generate_json(self, request: ModelRequest, model: str) -> ModelResult:
        return ModelResult(data={"elements": []}, model=model)


def expected_step(defect: str) -> str:
    if defect in EXPECTED:
        return EXPECTED[defect]
    if defect.endswith("_in_note") or defect.endswith("_not_documented"):
        return "fix"  # a fix from the note, or a doctor query
    raise KeyError(defect)


@dataclass
class TriageReport:
    cases: int = 0
    correct: int = 0
    wrongful_write_offs: int = 0  # gate: 0
    confusion: Counter[str] = field(default_factory=Counter)
    by_defect: dict[str, list[int]] = field(default_factory=lambda: defaultdict(lambda: [0, 0]))
    wrong: list[dict[str, str]] = field(default_factory=list)

    @property
    def accuracy(self) -> float:
        return self.correct / self.cases if self.cases else 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "cases": self.cases,
            "correct": self.correct,
            "accuracy": round(self.accuracy, 4),
            "wrongful_write_offs": self.wrongful_write_offs,
            "confusion": dict(self.confusion),
            "by_defect": {k: {"correct": v[0], "cases": v[1]} for k, v in sorted(self.by_defect.items())},
            "wrong": self.wrong[:25],
        }


def _step(svc: Any, case: ClaimCase) -> str:
    def pending(kind: str) -> bool:
        return (
            svc.session.query(Proposal).filter_by(case_id=case.id, action_type=kind, status="pending").count()
            > 0
        )

    if pending("write_off"):
        return "write_off"
    if svc.session.query(Draft).filter_by(case_id=case.id, kind="appeal").count():
        return "appeal"
    if pending("apply_claim_fix") or pending("send_doctor_query"):
        return "fix"
    if case.escalation_reason or any(f.status == "open" for f in case.findings):
        return "person"
    return "nothing"


def _response(case: Case) -> ClaimResponse:
    claim = case.claim
    reason = sorted(case.expects)[0]
    rejected = (
        claim.items[-1].sequence
        if case.defect in {"duplicate_line", "service_wrong_gender", "service_wrong_age"}
        else claim.items[0].sequence
    )
    if case.defect in {
        "above_authorized_quantity",
        "preauth_not_referenced",
        "preauth_never_requested",
        "auth_expired",
        "too_frequent",
    }:
        auth_codes = set(case.auths[0].services) if case.auths else set()
        lab = {"DEMO-LAB-HBA1C", "DEMO-LAB-LIPID"}
        rejected = (
            next(i.sequence for i in claim.items if i.code in (auth_codes or lab))
            if (auth_codes or any(i.code in lab for i in claim.items))
            else rejected
        )
    items = [
        ClaimOutcome(
            item_sequence=i.sequence,
            outcome="rejected" if i.sequence == rejected else "approved",
            reasons=[reason] if i.sequence == rejected else [],
            eligible=i.net,
            benefit=Decimal(0) if i.sequence == rejected else i.net,
        )
        for i in claim.items
    ]
    return ClaimResponse(
        id=f"res-{claim.id}-{case.defect}",
        claim_identifier=claim.identifier,
        insurer_license=claim.insurer.license,
        created=claim.created + timedelta(days=4),
        outcome="partial" if len(items) > 1 else "rejected",
        items=items,
    )


def _earlier(claim: Claim, past: PastService) -> Claim:
    """The patient's earlier claim that a history entry stands for."""
    earlier = claim.model_copy(deep=True)
    earlier.id = earlier.identifier = past.claim_identifier
    earlier.encounter.identifier += "-earlier"
    earlier.created = earlier.created - (claim.service_date() - past.serviced)
    earlier.practitioner.specialty = past.specialty
    first = earlier.items[0].model_copy(update={"code": past.code, "serviced": past.serviced})
    earlier.items = [first]
    earlier.total = earlier.expected_total()
    return earlier


def evaluate_triage(count: int = 160, per_defect: int = 6) -> TriageReport:
    report = TriageReport()
    visits = [v for v in generate(count) if v.claim.coverage.payer_license != "DEMO-INS-X"]
    cases = inject_all(visits, per_defect=per_defect, seed=21)
    rng = random.Random(4)
    with tempfile.TemporaryDirectory() as tmp:
        for n, case in enumerate(cases):
            svc = eval_services(
                f"muk-{case.visit.clinic}",
                Path(tmp) / str(n),
                case.claim.created + timedelta(days=rng.randint(1, 3)),
                FindsNothing(),
                "stub",
            )
            for auth in case.auths:
                ingest_auth(svc, auth)
            for past in case.history:
                ingest_claim(svc, claim_bundle(_earlier(case.claim, past)), source="history")
            row = ingest_claim(svc, claim_bundle(case.claim), source=case.defect)
            row.note_text = case.visit.note.text
            row.state = "ready"
            apply_event(svc, row, CaseEvent.SENT_BY_STAFF, "user:billing")
            ingest_response(svc, claim_response_bundle(_response(case), case.claim))
            got, want = _step(svc, row), expected_step(case.defect)
            report.cases += 1
            report.correct += got == want
            report.confusion[f"{want}->{got}"] += 1
            report.by_defect[case.defect][0] += got == want
            report.by_defect[case.defect][1] += 1
            if got == "write_off" and want in FIXABLE_STEPS:
                report.wrongful_write_offs += 1
            if got != want:
                report.wrong.append(
                    {
                        "defect": case.defect,
                        "expected": want,
                        "got": got,
                        "escalation": (row.escalation_reason or "")[:120],
                    }
                )
            svc.session.close()
    return report
