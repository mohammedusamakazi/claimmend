"""Payer allow-list eval, through the real intake path.

Every claim of a payer that is not on the allow-list must be skipped: no clinical data stored, no
rule run, no finding, no proposal, no model call, no note read. Listed payers must all be processed.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from claimmend.fhir.build import claim_bundle
from claimmend.intake import ingest_claim, ingest_note
from claimmend.models import Finding, ModelCall, Proposal
from evals.harness import eval_services
from synth.visits import generate


@dataclass
class PayerReport:
    unlisted_claims: int = 0
    unlisted_skipped: int = 0
    unlisted_processed: int = 0  # gate: must be 0
    listed_claims: int = 0
    listed_processed: int = 0

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def evaluate_payers(count: int = 200) -> PayerReport:
    report = PayerReport()
    visits = generate(count)
    with tempfile.TemporaryDirectory() as tmp:
        services = {
            clinic: eval_services(
                f"muk-{clinic}", Path(tmp) / clinic, max(v.claim.created for v in visits) + timedelta(days=1)
            )
            for clinic in ("family", "skin")
        }
        for visit in visits:
            svc = services[visit.clinic]
            case = ingest_claim(svc, claim_bundle(visit.claim), source=visit.claim.id)
            ingest_note(svc, visit.note.encounter_id, visit.note.text)
            listed = svc.allow_list.find(visit.claim.coverage.payer_license) is not None
            if listed:
                report.listed_claims += 1
                report.listed_processed += case.state != "skipped_payer"
                continue
            report.unlisted_claims += 1
            report.unlisted_skipped += case.state == "skipped_payer"
            touched = (
                bool(case.bundle)
                or bool(case.original_bundle)
                or bool(case.note_text)
                or bool(case.patient_ref)
                or _count(svc, Finding, case.id)
                or _count(svc, Proposal, case.id)
            )
            report.unlisted_processed += bool(touched)
        for svc in services.values():
            calls = svc.session.execute(select(func.count(ModelCall.id))).scalar_one()
            assert calls == 0, "the rules path never calls a model"
            svc.session.close()
    return report


def _count(svc: Any, model: Any, case_id: int) -> int:
    return int(svc.session.execute(select(func.count(model.id)).where(model.case_id == case_id)).scalar_one())
