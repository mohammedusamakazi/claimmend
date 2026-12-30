"""Everything ClaimMend produces or reads, written as files for the HL7 validator (fhir.yml).

    python -m synth.fhir_fixtures --out data/fhir

- `claims/`: clean synthetic claims (the generator's baseline; all must validate)
- `responses/`: claim responses as the simulated insurers send them (approved, partial, rejected)
- `drafts/`: claims after each kind of fix ClaimMend can apply, i.e. what it writes back to the HIS

Defective claims are deliberately not validated: many defects (a missing treatment plan) are
exactly what the profile itself would reject, and finding them first is ClaimMend's job.
"""

from __future__ import annotations

import argparse
import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from claimmend.claims import ClaimOutcome, ClaimResponse
from claimmend.fhir.build import claim_bundle, claim_response_bundle
from claimmend.fixes import (
    AddAttachment,
    AddPreauthRef,
    Fix,
    RecalculateAmounts,
    ReplaceServiceCode,
    SetDiagnosisType,
    SetItemQuantity,
    SetOccupation,
    SetSupportingText,
    SetVitalSign,
    apply_fix,
)
from synth.documents import document_reference
from synth.visits import Visit, generate


def _response(visit: Visit, index: int) -> ClaimResponse:
    claim = visit.claim
    outcome = ("approved", "partial", "rejected")[index % 3]
    reasons = ("SE-1-8", "CV-1-9", "BE-1-4", "SE-1-3", "AD-2-4")
    items = []
    for item in claim.items:
        rejected = outcome == "rejected" or (outcome == "partial" and item.sequence == 1)
        items.append(
            ClaimOutcome(
                item_sequence=item.sequence,
                outcome="rejected" if rejected else "approved",
                reasons=[reasons[index % len(reasons)]] if rejected else [],
                eligible=item.net,
                benefit=Decimal("0") if rejected else item.net - item.patient_share,
            )
        )
    if outcome == "partial" and len(items) == 1:
        outcome = "rejected"
    return ClaimResponse(
        id=f"res-{claim.id}",
        claim_identifier=claim.identifier,
        insurer_license=claim.insurer.license,
        created=claim.created + timedelta(days=3),
        outcome=outcome,  # type: ignore[arg-type]
        items=items,
    )


def _fixes(visit: Visit) -> list[Fix]:
    claim = visit.claim
    plan = visit.truth.get("treatment-plan") or "Plan documented in the visit note."
    return [
        SetSupportingText(category="treatment-plan", text=plan[:250]),
        SetVitalSign(category="pulse", value=Decimal("72")),
        SetDiagnosisType(sequence=1, diagnosis_type="principal"),
        SetItemQuantity(sequence=1, quantity=Decimal("1")),
        RecalculateAmounts(),
        AddPreauthRef(ref=f"PA-{claim.identifier}"),
        SetOccupation(occupation="business"),
        ReplaceServiceCode(
            sequence=1, code="DEMO-FUP", display="Follow-up consultation", unit_price=Decimal("0")
        ),
        AddAttachment(
            **{
                k: v
                for k, v in document_reference(
                    claim.identifier_system.rsplit("/identifiers/", 1)[0],
                    f"note-{claim.identifier}",
                    "visit-note.pdf",
                    claim.created.date().isoformat(),
                ).items()
                if k in {"title", "url", "size", "hash", "creation"}
            }
        ),
    ]


def write(out: Path, count: int) -> dict[str, int]:
    visits = generate(count)
    counts = {"claims": 0, "responses": 0, "drafts": 0}
    for folder in counts:
        (out / folder).mkdir(parents=True, exist_ok=True)
    for index, visit in enumerate(visits):
        bundle = claim_bundle(visit.claim)
        (out / "claims" / f"{visit.claim.id}.json").write_text(
            json.dumps(bundle, ensure_ascii=False), "utf-8"
        )
        counts["claims"] += 1
        response = claim_response_bundle(_response(visit, index), visit.claim)
        (out / "responses" / f"{visit.claim.id}.json").write_text(
            json.dumps(response, ensure_ascii=False), "utf-8"
        )
        counts["responses"] += 1
        if index < 9:  # one claim per fix kind is enough to prove the edited structure stays valid
            fix = _fixes(visit)[index]
            draft, _ = apply_fix(bundle, fix)
            path = out / "drafts" / f"{visit.claim.id}-{fix.kind}.json"
            path.write_text(json.dumps(draft, ensure_ascii=False), "utf-8")
            counts["drafts"] += 1
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--count", type=int, default=60)
    args = parser.parse_args()
    print(write(args.out, args.count))


if __name__ == "__main__":
    main()
