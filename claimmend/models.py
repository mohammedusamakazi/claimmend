"""Database tables. One installation serves one clinic (single-tenant), so there is no tenant column."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON}


def _now() -> Any:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class Setting(Base):
    """Runtime switches the owner can change: kill switch, autonomy levels, demo clock."""

    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSON)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16))  # billing | coder | owner | operator
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # Sessions signed in before this moment are no longer valid (password changed, user disabled).
    sessions_valid_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


class Doctor(Base):
    __tablename__ = "doctors"
    id: Mapped[int] = mapped_column(primary_key=True)
    license: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(254))
    language: Mapped[str] = mapped_column(String(8), default="en")
    opted_in: Mapped[bool] = mapped_column(Boolean, default=False)  # WhatsApp/e-mail queries
    created_at: Mapped[datetime] = _now()


class ClaimCase(Base):
    """One claim (or prior-authorization request), from first draft to final response."""

    __tablename__ = "claim_cases"
    id: Mapped[int] = mapped_column(primary_key=True)
    claim_identifier: Mapped[str] = mapped_column(String(64), unique=True)
    use: Mapped[str] = mapped_column(String(16), default="claim")
    encounter: Mapped[str] = mapped_column(String(64), index=True)
    patient_ref: Mapped[str] = mapped_column(String(64), index=True)
    payer_license: Mapped[str] = mapped_column(String(32), index=True)
    doctor_license: Mapped[str] = mapped_column(String(32), index=True)
    service_date: Mapped[date] = mapped_column(Date)
    state: Mapped[str] = mapped_column(String(16), index=True, default="received")
    skip_reason: Mapped[str | None] = mapped_column(Text)
    original_bundle: Mapped[dict[str, Any]] = mapped_column(JSON)
    bundle: Mapped[dict[str, Any]] = mapped_column(JSON)  # current draft, with approved fixes
    note_text: Mapped[str | None] = mapped_column(Text)
    note_language: Mapped[str | None] = mapped_column(String(8))
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"))
    paid: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    predicted_reasons: Mapped[list[Any]] = mapped_column(JSON, default=list)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    escalation_reason: Mapped[str | None] = mapped_column(Text)
    resubmissions: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = _now()
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    findings: Mapped[list[Finding]] = relationship(back_populates="case", order_by="Finding.id")


class Finding(Base):
    __tablename__ = "findings"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("claim_cases.id"), index=True)
    source: Mapped[str] = mapped_column(String(16))  # rule | validator | note | response
    rule_id: Mapped[str] = mapped_column(String(64))
    reason_code: Mapped[str | None] = mapped_column(String(16), index=True)
    severity: Mapped[str] = mapped_column(String(8))  # block | warn | info
    message: Mapped[str] = mapped_column(Text)
    item_sequence: Mapped[int | None] = mapped_column(Integer)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | resolved | dismissed
    created_at: Mapped[datetime] = _now()

    case: Mapped[ClaimCase] = relationship(back_populates="findings")


class Response(Base):
    """An insurer's claim response (through the HIS)."""

    __tablename__ = "responses"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("claim_cases.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(64), unique=True)
    outcome: Mapped[str] = mapped_column(String(16))
    reason_codes: Mapped[list[Any]] = mapped_column(JSON, default=list)
    benefit: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"))
    triage: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    bundle: Mapped[dict[str, Any]] = mapped_column(JSON)
    received_at: Mapped[datetime] = _now()


class PriorAuth(Base):
    __tablename__ = "prior_auths"
    id: Mapped[int] = mapped_column(primary_key=True)
    ref: Mapped[str] = mapped_column(String(64), unique=True)
    patient_ref: Mapped[str] = mapped_column(String(64), index=True)
    payer_license: Mapped[str] = mapped_column(String(32))
    services: Mapped[dict[str, Any]] = mapped_column(JSON)  # code -> approved quantity
    start: Mapped[date] = mapped_column(Date)
    end: Mapped[date] = mapped_column(Date)


class Draft(Base):
    """Text ClaimMend drafted for staff: information messages and appeals. Never sent by ClaimMend."""

    __tablename__ = "drafts"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("claim_cases.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # information_message | appeal
    text: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list[Any]] = mapped_column(JSON, default=list)
    reason_codes: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = _now()


class Message(Base):
    """Doctor queries (outbound) and replies (inbound)."""

    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("claim_cases.id"), index=True)
    doctor_license: Mapped[str] = mapped_column(String(32), index=True)
    direction: Mapped[str] = mapped_column(String(3))  # in | out
    channel: Mapped[str] = mapped_column(String(16))  # inapp | whatsapp | email
    external_id: Mapped[str | None] = mapped_column(String(128), unique=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(80), unique=True)  # the proposal's key
    body: Mapped[str] = mapped_column(Text, default="")
    template: Mapped[str | None] = mapped_column(String(64))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


class Correction(Base):
    """A staff correction to the note reader; reused as an example for later notes."""

    __tablename__ = "corrections"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("claim_cases.id"))
    element: Mapped[str] = mapped_column(String(64))
    model_value: Mapped[str | None] = mapped_column(Text)
    corrected_value: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _now()


class LearnedRule(Base):
    """A proposed insurer rule from repeated rejections. Enters the pack only when a person approves."""

    __tablename__ = "learned_rules"
    __table_args__ = (UniqueConstraint("payer_license", "rule_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    payer_license: Mapped[str] = mapped_column(String(32))
    rule_id: Mapped[str] = mapped_column(String(64))
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)  # the latest proposed version
    approved_definition: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # what checks apply now
    evidence_cases: Mapped[list[Any]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="proposed")  # proposed | approved | rejected
    version: Mapped[int] = mapped_column(Integer, default=1)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _now()


class Proposal(Base):
    __tablename__ = "proposals"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("claim_cases.id"), index=True)
    action_type: Mapped[str] = mapped_column(String(32), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(16))  # rules | notes | triage | staff
    rationale: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float | None] = mapped_column(Float)
    outcome: Mapped[str] = mapped_column(String(16))
    reasons: Mapped[list[Any]] = mapped_column(JSON, default=list)
    approver_role: Mapped[str | None] = mapped_column(String(16))
    approvals_needed: Mapped[int] = mapped_column(Integer, default=0)
    value_delta: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"))
    status: Mapped[str] = mapped_column(String(16), index=True)
    # pending | approved | rejected | executed | failed | shadowed | denied | deferred
    idempotency_key: Mapped[str] = mapped_column(String(80), unique=True)
    # The claim version a claim change was computed on; executing it on another version is refused.
    bundle_version: Mapped[str | None] = mapped_column(String(16))
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    staff_verdict: Mapped[str | None] = mapped_column(String(16))  # agree | disagree | critical
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = _now()

    approvals: Mapped[list[Approval]] = relationship(back_populates="proposal", order_by="Approval.id")


class Approval(Base):
    """One person's decision on a proposal. Two-person proposals need two different users."""

    __tablename__ = "approvals"
    __table_args__ = (UniqueConstraint("proposal_id", "user_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("proposals.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str] = mapped_column(String(16))
    decision: Mapped[str] = mapped_column(String(8))  # approve | reject
    comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = _now()

    proposal: Mapped[Proposal] = relationship(back_populates="approvals")


class ModelCall(Base):
    __tablename__ = "model_calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    purpose: Mapped[str] = mapped_column(String(32))  # read_note | draft_message
    model: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    prompt_sha256: Mapped[str] = mapped_column(String(64))
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()


class Job(Base):
    """Durable background work (checks, rechecks, deadlines, inbound files). See claimmend/jobs.py."""

    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    last_error: Mapped[str | None] = mapped_column(Text)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # lease while running
    dedupe_key: Mapped[str | None] = mapped_column(String(128), unique=True)
    created_at: Mapped[datetime] = _now()


class AuditEntry(Base):
    """Append-only, hash-chained. Each row's hash covers its content and the previous row's hash."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actor: Mapped[str] = mapped_column(String(64))  # system | model | user:<name> | his
    event: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[str] = mapped_column(String(64))
    data: Mapped[dict[str, Any]] = mapped_column(JSON)
    # Set by audit.seal right after the writing transaction commits.
    seq: Mapped[int | None] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), unique=True)
    prev_hash: Mapped[str | None] = mapped_column(String(64))
    hash: Mapped[str | None] = mapped_column(String(64), unique=True)
