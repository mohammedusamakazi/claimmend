"""Simulated insurers that adjudicate claims the way the official rejection reasons describe.

Written separately from ClaimMend's rule engine on purpose: the insurer is the referee, so it must
not share ClaimMend's code. Each insurer also has contract terms the clinic's file gets wrong or
does not have (hidden rules), and a small share of rejections nothing can prevent. Random outcomes
are seeded by claim number, so the same claim gets the same verdict in every arm of a simulation.
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from claimmend.claims import Claim, ClaimOutcome, ClaimResponse, PriorAuthorization
from claimmend.codes import CodeList
from claimmend.fhir import systems as s

TEXTS = {
    s.CHIEF_COMPLAINT: "SE-1-3",
    "history-of-present-illness": "SE-1-2",
    "patient-history": "SE-1-5",
    "physical-examination": "SE-1-4",
    "treatment-plan": "SE-1-8",
}
CONSULTS = {"83600-00-10", "DEMO-CONS-GP"}


@dataclass
class Contract:
    """What the insurer really applies."""

    followup_days: int = 14
    submission_days: int = 30
    preauth_codes: frozenset[str] = frozenset()
    frequency: dict[str, tuple[int, int]] = field(default_factory=dict)  # code -> (times, days)
    medical_denial_rate: float = 0.012  # MN-1-1: clinical review disagrees
    limit_reached_rate: float = 0.008  # CV-1-8: the member's annual limit is used up


# What each demo insurer really applies. Compare config/clinics/*.yaml, the clinic's file:
#   A: follow-ups for 21 days, the file says 14
#   B: prior authorization for the ECG, the file does not say so
#   C: HbA1c once in 120 days, the code list says 90
CONTRACTS: dict[str, Contract] = {
    "DEMO-INS-A": Contract(followup_days=21),
    "DEMO-INS-B": Contract(submission_days=45, preauth_codes=frozenset({"DEMO-ECG"})),
    "DEMO-INS-C": Contract(
        followup_days=10,
        preauth_codes=frozenset({"DEMO-ECG", "DEMO-CRYO"}),
        frequency={"DEMO-LAB-HBA1C": (1, 120)},
    ),
}


@dataclass(frozen=True)
class Seen:
    patient: str
    code: str
    serviced: date
    specialty: str
    claim: str


class SimulatedInsurer:
    def __init__(self, license: str, codes: CodeList, contract: Contract | None = None) -> None:
        self.license = license
        self.codes = codes
        self.contract = contract or CONTRACTS.get(license, Contract())
        self.paid: list[Seen] = []  # services it has accepted, its memory of each member
        self.auths: dict[str, PriorAuthorization] = {}

    def authorize(self, auth: PriorAuthorization) -> None:
        self.auths[auth.ref] = auth

    def remember(self, claim: Claim) -> None:
        """Services paid before the simulation starts (last quarter's claims)."""
        self.paid += [
            Seen(claim.patient.id, i.code, i.serviced, claim.practitioner.specialty, claim.identifier)
            for i in claim.items
        ]

    def _chance(self, claim: Claim, salt: str) -> float:
        digest = hashlib.sha256(f"{claim.identifier.split('-R')[0]}:{salt}".encode()).digest()
        return random.Random(digest).random()

    def _documentation(self, claim: Claim) -> list[str]:
        reasons = []
        if any((i := claim.info(v)) is None or i.quantity is None for v in s.VITAL_SIGNS):
            reasons.append("SE-1-1")
        for category, reason in TEXTS.items():
            info = claim.info(category)
            if (
                info is None
                or len((info.text or "").strip()) < 3
                or (info.text or "").strip().lower() in {"to be decided", "n/a", "-"}
            ):
                reasons.append(reason)
        if (claim.patient.occupation or "unknown") == "unknown":
            reasons.append("SE-1-10")
        if len(claim.principal_diagnoses()) != 1 or any(not d.type for d in claim.diagnoses):
            reasons.append("SE-1-7")
        labs = [i for i in claim.items if (c := self.codes.service(i.code)) and c.kind == "lab"]
        if labs and ((info := claim.info("investigation-result")) is None or not info.code):
            reasons.append("SE-1-6")
        return reasons

    def adjudicate(self, claim: Claim, received: date) -> ClaimResponse:
        contract = self.contract
        lines: dict[int, str] = {}
        first = claim.items[0].sequence

        def reject(sequence: int, reason: str) -> None:
            lines.setdefault(sequence, reason)

        if (received - claim.service_date()).days > contract.submission_days:
            for item in claim.items:
                reject(item.sequence, "AD-2-5")
        for reason in self._documentation(claim):
            reject(first, reason)
        age = claim.age_on(claim.service_date())
        for dx in claim.diagnoses:
            code = self.codes.diagnosis(dx.code)
            if code and not code.gender_ok(claim.patient.gender):
                reject(first, "AD-3-6")
            if code and not code.age_ok(age):
                reject(first, "AD-3-5")
        member = [p for p in self.paid if p.patient == claim.patient.id and p.claim != claim.identifier]
        seen_today: set[tuple[str, date]] = set()
        for item in claim.items:
            service = self.codes.service(item.code)
            if claim.coverage.start and item.serviced < claim.coverage.start:
                reject(item.sequence, "AD-2-3")
            if item.serviced < claim.patient.birth_date:
                reject(item.sequence, "AD-2-1")
            if claim.patient.deceased_date and item.serviced > claim.patient.deceased_date:
                reject(item.sequence, "AD-2-2")
            if item.quantity is None or item.quantity <= 0:
                reject(item.sequence, "SE-1-9")
            if abs(item.net - item.expected_net()) > Decimal("0.01"):
                reject(item.sequence, "BE-1-6")
            if service and not service.gender_ok(claim.patient.gender):
                reject(item.sequence, "AD-3-8")
            if service and not service.age_ok(claim.age_on(item.serviced)):
                reject(item.sequence, "AD-3-7")
            key = (item.code, item.serviced)
            if key in seen_today or any((p.code, p.serviced) == key for p in member):
                reject(item.sequence, "AD-2-4")
            seen_today.add(key)
            if (service and service.preauth) or item.code in contract.preauth_codes:
                valid = [
                    a
                    for a in self.auths.values()
                    if a.ref in claim.preauth_refs
                    and item.code in a.services
                    and a.patient_id == claim.patient.id
                ]
                if not valid:
                    reject(item.sequence, "BE-1-4")
                elif not any(a.start <= item.serviced <= a.end for a in valid):
                    reject(item.sequence, "AD-2-6")
                elif (item.quantity or 0) > sum(a.services[item.code] for a in valid):
                    reject(item.sequence, "BE-1-5")
            if item.code in CONSULTS:
                earlier = [
                    p
                    for p in member
                    if p.code in CONSULTS | {"DEMO-FUP"}
                    and p.specialty == claim.practitioner.specialty
                    and 0 < (item.serviced - p.serviced).days <= contract.followup_days
                ]
                if earlier:
                    reject(item.sequence, "CV-1-9")
            limit = contract.frequency.get(item.code) or (service.max_per_days if service else None)
            if limit:
                times, days = limit
                if (
                    sum(
                        1
                        for p in member
                        if p.code == item.code and 0 <= (item.serviced - p.serviced).days < days
                    )
                    >= times
                ):
                    reject(item.sequence, "CV-3-2")
        # Outcomes no claim fix prevents, the same for a claim however it was prepared.
        if self._chance(claim, "MN") < contract.medical_denial_rate:
            reject(claim.items[-1].sequence, "MN-1-1")
        if self._chance(claim, "CV") < contract.limit_reached_rate:
            for item in claim.items:
                reject(item.sequence, "CV-1-8")

        outcomes = []
        for item in claim.items:
            found = lines.get(item.sequence)
            outcomes.append(
                ClaimOutcome(
                    item_sequence=item.sequence,
                    outcome="rejected" if found else "approved",
                    reasons=[found] if found else [],
                    eligible=item.net,
                    benefit=Decimal("0") if found else item.net - item.patient_share,
                )
            )
            if not found:
                self.paid.append(
                    Seen(
                        claim.patient.id,
                        item.code,
                        item.serviced,
                        claim.practitioner.specialty,
                        claim.identifier,
                    )
                )
        rejected = sum(1 for o in outcomes if o.outcome == "rejected")
        outcome = "approved" if not rejected else "rejected" if rejected == len(outcomes) else "partial"
        return ClaimResponse(
            id=f"RES-{claim.identifier}-{received.isoformat()}",
            claim_identifier=claim.identifier,
            insurer_license=self.license,
            created=claim.created.replace(year=received.year, month=received.month, day=received.day),
            outcome=outcome,  # type: ignore[arg-type]
            items=outcomes,
        )


def insurers(codes: CodeList) -> dict[str, SimulatedInsurer]:
    return {
        lic: SimulatedInsurer(lic, codes) for lic in ("DEMO-INS-A", "DEMO-INS-B", "DEMO-INS-C", "DEMO-INS-X")
    }
