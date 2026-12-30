"""Typed action proposals and their permission tiers.

Nothing changes a claim or contacts anyone except by turning a proposal into an action through the
policy engine and the executor. What ClaimMend must never do (submit to NPHIES, contact patients or
insurers, change dates of service, change patient or member identity, add a service or a diagnosis,
delete records) does not exist as an action type, so no model output can ask for it.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import IntEnum, StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from claimmend.fixes import Fix


class Tier(StrEnum):
    INTERNAL = "internal"  # drafts and bookkeeping inside ClaimMend; nothing leaves the system
    LOW_RISK = "low_risk"  # may run on its own at autonomy level 2, within limits
    APPROVAL = "approval"  # always one person (coder role for code changes)
    TWO_PERSON = "two_person"  # two different people, the second with the owner role


class Autonomy(IntEnum):
    SHADOW = 0  # checks run and findings are recorded; nothing is sent or written
    SUGGEST = 1  # proposals go to the review queue
    ACT = 2  # low-risk actions run on their own within policy limits


class _Action(BaseModel):
    case_id: int


class SendDoctorQuery(_Action):
    type: Literal["send_doctor_query"] = "send_doctor_query"
    doctor_license: str
    elements: list[str]  # missing documentation elements, e.g. ["treatment-plan"]
    template: str = "doctor_query"


class AttachExistingDocument(_Action):
    type: Literal["attach_existing_document"] = "attach_existing_document"
    document_id: int  # a document the HIS already holds for this encounter
    title: str
    url: str
    size: int
    hash: str
    creation: str


class ScheduleRecheck(_Action):
    type: Literal["schedule_recheck"] = "schedule_recheck"
    at: datetime


class ApplyClaimFix(_Action):
    type: Literal["apply_claim_fix"] = "apply_claim_fix"
    fix: Fix
    finding_ids: list[int] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)  # verbatim quotes the fix relies on
    value_delta: Decimal = Decimal("0")  # change in the claim total, in riyals


class MarkReady(_Action):
    type: Literal["mark_ready"] = "mark_ready"


class WriteOff(_Action):
    type: Literal["write_off"] = "write_off"
    reason: str


class DraftInformationMessage(_Action):
    type: Literal["draft_information_message"] = "draft_information_message"
    text: str
    evidence: list[str] = Field(default_factory=list)


class DraftAppeal(_Action):
    type: Literal["draft_appeal"] = "draft_appeal"
    text: str
    reason_codes: list[str]
    evidence: list[str] = Field(default_factory=list)


class Escalate(_Action):
    type: Literal["escalate"] = "escalate"
    reason: str


Action = Annotated[
    SendDoctorQuery
    | AttachExistingDocument
    | ScheduleRecheck
    | ApplyClaimFix
    | MarkReady
    | WriteOff
    | DraftInformationMessage
    | DraftAppeal
    | Escalate,
    Field(discriminator="type"),
]


class ActionEnvelope(BaseModel):
    action: Action


TIERS: dict[str, Tier] = {
    "send_doctor_query": Tier.LOW_RISK,
    "attach_existing_document": Tier.APPROVAL,  # changes the claim: a person approves
    "schedule_recheck": Tier.LOW_RISK,
    "apply_claim_fix": Tier.APPROVAL,  # raised to TWO_PERSON by the policy when it adds money
    "mark_ready": Tier.APPROVAL,
    "write_off": Tier.APPROVAL,
    "draft_information_message": Tier.INTERNAL,
    "draft_appeal": Tier.INTERNAL,
    "escalate": Tier.INTERNAL,
}

OUTBOUND_ACTIONS = frozenset({"send_doctor_query"})
CLAIM_CHANGES = frozenset({"apply_claim_fix", "attach_existing_document", "mark_ready", "write_off"})
# Highest autonomy level allowed per action in this version, whatever the clinic profile says.
MAX_AUTONOMY: dict[str, Autonomy] = {
    "send_doctor_query": Autonomy.ACT,
    "attach_existing_document": Autonomy.SUGGEST,
    "schedule_recheck": Autonomy.ACT,
    "apply_claim_fix": Autonomy.SUGGEST,
    "mark_ready": Autonomy.SUGGEST,
    "write_off": Autonomy.SUGGEST,
}


def tier_of(action: Action) -> Tier:
    if isinstance(action, ApplyClaimFix) and action.value_delta > 0:
        return Tier.TWO_PERSON
    return TIERS[action.type]


def effective_autonomy(action_type: str, configured: int) -> Autonomy:
    cap = MAX_AUTONOMY.get(action_type, Autonomy.ACT)
    return Autonomy(min(int(configured), int(cap)))
