"""The typed view of a claim that rules, the note reader and triage work on.

It holds only the subset of the NPHIES professional claim that ClaimMend reads. The raw FHIR bundle is
always kept alongside (see `claimmend.fhir`), so nothing the HIS sent is lost and write-back edits the
original document instead of regenerating it.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

Gender = Literal["male", "female", "unknown", "other"]
ZERO = Decimal("0")


class Patient(BaseModel):
    id: str
    identifier: str  # national ID or iqama number
    family: str
    given: list[str]
    gender: Gender
    birth_date: date
    deceased_date: date | None = None
    occupation: str | None = None
    phone: str | None = None


class Coverage(BaseModel):
    id: str
    member_id: str
    payer_license: str  # the insurer that pays; the payer allow-list is checked on this
    start: date | None = None
    end: date | None = None
    plan: str = ""
    network: str = ""
    relationship: str = "self"


class Practitioner(BaseModel):
    id: str
    license: str
    family: str
    given: list[str]
    specialty: str  # NPHIES practice code, e.g. 08.00


class Encounter(BaseModel):
    id: str
    identifier: str
    start: datetime
    service_event_type: Literal["ICSE", "SCSE"] = "ICSE"  # initial or subsequent visit
    service_type: str = "acute-care"


class SupportingInfo(BaseModel):
    sequence: int
    category: str
    text: str | None = None  # valueString, or the text of a coded value
    code: str | None = None
    code_system: str | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    attachment_title: str | None = None
    # The FHIR Attachment of a document the HIS holds (title, creation, and url + size + hash, or
    # data). ClaimMend passes it through as it is and never creates document content.
    attachment: dict[str, Any] | None = None


class Diagnosis(BaseModel):
    sequence: int
    code: str
    display: str = ""
    type: str | None = "principal"


class Item(BaseModel):
    sequence: int
    system: str
    code: str
    display: str = ""
    serviced: date
    quantity: Decimal | None = Decimal("1")
    unit_price: Decimal
    tax: Decimal = ZERO
    patient_share: Decimal = ZERO
    net: Decimal
    diagnosis_sequences: list[int] = Field(default_factory=lambda: [1])
    information_sequences: list[int] = Field(default_factory=list)
    invoice: str = ""

    def expected_net(self) -> Decimal:
        return (self.quantity or ZERO) * self.unit_price + self.tax


class Organization(BaseModel):
    id: str
    license: str
    name: str


class Claim(BaseModel):
    """One outpatient professional claim (or prior-authorization request) as ClaimMend sees it."""

    id: str
    identifier: str
    identifier_system: str
    use: Literal["claim", "preauthorization"] = "claim"
    claim_type: str = "professional"
    subtype: str = "op"
    created: datetime
    episode: str
    provider: Organization
    insurer: Organization
    patient: Patient
    coverage: Coverage
    practitioner: Practitioner
    encounter: Encounter
    supporting_info: list[SupportingInfo] = Field(default_factory=list)
    diagnoses: list[Diagnosis] = Field(default_factory=list)
    items: list[Item] = Field(default_factory=list)
    total: Decimal = ZERO
    preauth_refs: list[str] = Field(default_factory=list)

    # ------------------------------------------------------------------ helpers for rules
    def info(self, category: str) -> SupportingInfo | None:
        return next((s for s in self.supporting_info if s.category == category), None)

    def principal_diagnoses(self) -> list[Diagnosis]:
        return [d for d in self.diagnoses if d.type == "principal"]

    def service_date(self) -> date:
        dates = [i.serviced for i in self.items]
        return min(dates) if dates else self.encounter.start.date()

    def age_on(self, day: date) -> int:
        born = self.patient.birth_date
        return day.year - born.year - ((day.month, day.day) < (born.month, born.day))

    def expected_total(self) -> Decimal:
        return sum((i.net for i in self.items), ZERO)


class VisitNote(BaseModel):
    """The doctor's note for an encounter, as text (from the HIS, or OCR of a scanned page)."""

    encounter_id: str
    text: str
    language: Literal["en", "ar", "mixed"] = "en"
    source: Literal["his", "pdf", "scan"] = "his"
    pages: list[str] = Field(default_factory=list)  # per-page text when the note came from a PDF


class PriorAuthorization(BaseModel):
    """An approved prior authorization, as the HIS (or the insurer's response) records it."""

    ref: str
    patient_id: str
    payer_license: str
    services: dict[str, Decimal]  # service code -> approved quantity
    start: date
    end: date


class PastService(BaseModel):
    """One billed service from the patient's claim history (for follow-up and frequency rules)."""

    claim_identifier: str
    patient_id: str
    payer_license: str
    code: str
    serviced: date
    specialty: str
    practitioner_license: str


class ClaimOutcome(BaseModel):
    """The adjudication of one item in a claim response."""

    item_sequence: int
    outcome: Literal["approved", "rejected", "partial", "pended", "not-required"]
    reasons: list[str] = Field(default_factory=list)  # official adjudication-reason codes
    eligible: Decimal = ZERO
    benefit: Decimal = ZERO


class ClaimResponse(BaseModel):
    id: str
    claim_identifier: str
    insurer_license: str
    created: datetime
    outcome: Literal["approved", "rejected", "partial", "pended"]
    items: list[ClaimOutcome] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)  # adjudication-error codes, if any
    note: str = ""

    def reason_codes(self) -> list[str]:
        seen: list[str] = []
        for item in self.items:
            for code in item.reasons:
                if code not in seen:
                    seen.append(code)
        return seen

    def benefit(self) -> Decimal:
        return sum((i.benefit for i in self.items), ZERO)
