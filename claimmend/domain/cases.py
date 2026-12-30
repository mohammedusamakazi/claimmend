"""Claim case states and the only allowed transitions (the state diagram in docs/architecture.md)."""

from __future__ import annotations

from enum import StrEnum


class CaseState(StrEnum):
    RECEIVED = "received"
    SKIPPED_PAYER = "skipped_payer"  # payer not on the allow-list: nothing else ever happens
    CHECKED = "checked"
    WAITING_DOCTOR = "waiting_doctor"
    WAITING_STAFF = "waiting_staff"
    READY = "ready"
    SENT = "sent"
    APPROVED = "approved"
    REJECTED = "rejected"
    TRIAGED = "triaged"
    FIX_DRAFTED = "fix_drafted"
    CLOSED = "closed"


class CaseEvent(StrEnum):
    PAYER_NOT_LISTED = "payer_not_listed"
    CHECKED = "checked"
    QUERY_SENT = "query_sent"
    NOTE_UPDATED = "note_updated"
    NEEDS_STAFF = "needs_staff"
    CLEAN = "clean"
    FIXES_APPROVED = "fixes_approved"
    SENT_BY_STAFF = "sent_by_staff"
    SENT_OUTSIDE = "sent_outside"  # a response arrived for a claim nobody marked as sent
    RESPONSE_APPROVED = "response_approved"
    RESPONSE_REJECTED = "response_rejected"
    TRIAGED = "triaged"
    FIX_DRAFTED = "fix_drafted"
    NOT_FIXABLE = "not_fixable"
    CLOSE = "close"


S, E = CaseState, CaseEvent
TRANSITIONS: dict[tuple[CaseState, CaseEvent], CaseState] = {
    (S.RECEIVED, E.PAYER_NOT_LISTED): S.SKIPPED_PAYER,
    (S.RECEIVED, E.CHECKED): S.CHECKED,
    (S.CHECKED, E.QUERY_SENT): S.WAITING_DOCTOR,
    (S.WAITING_STAFF, E.QUERY_SENT): S.WAITING_DOCTOR,
    (S.WAITING_DOCTOR, E.NOTE_UPDATED): S.CHECKED,
    (S.CHECKED, E.NOTE_UPDATED): S.CHECKED,
    (S.WAITING_STAFF, E.NOTE_UPDATED): S.CHECKED,
    (S.CHECKED, E.NEEDS_STAFF): S.WAITING_STAFF,
    (S.CHECKED, E.CLEAN): S.READY,
    (S.WAITING_STAFF, E.FIXES_APPROVED): S.READY,
    (S.READY, E.SENT_BY_STAFF): S.SENT,
    **{
        (state, E.SENT_OUTSIDE): S.SENT
        for state in (S.CHECKED, S.WAITING_DOCTOR, S.WAITING_STAFF, S.READY, S.TRIAGED, S.FIX_DRAFTED)
    },
    (S.SENT, E.RESPONSE_APPROVED): S.APPROVED,
    (S.SENT, E.RESPONSE_REJECTED): S.REJECTED,
    (S.REJECTED, E.TRIAGED): S.TRIAGED,
    (S.TRIAGED, E.FIX_DRAFTED): S.FIX_DRAFTED,
    (S.TRIAGED, E.NOT_FIXABLE): S.CLOSED,
    (S.FIX_DRAFTED, E.FIXES_APPROVED): S.READY,
    (S.APPROVED, E.CLOSE): S.CLOSED,
    (S.TRIAGED, E.CLOSE): S.CLOSED,
    (S.FIX_DRAFTED, E.CLOSE): S.CLOSED,
}

# States where ClaimMend may still act on the case (send queries, propose fixes).
ACTIVE_STATES = frozenset({S.CHECKED, S.WAITING_DOCTOR, S.WAITING_STAFF, S.TRIAGED, S.FIX_DRAFTED})
# States shown as work in queues and reports. Skipped cases never are.
WORK_STATES = frozenset(set(CaseState) - {S.SKIPPED_PAYER})


def can(state: CaseState, event: CaseEvent) -> bool:
    return (state, event) in TRANSITIONS


def transition(state: CaseState, event: CaseEvent) -> CaseState:
    try:
        return TRANSITIONS[(state, event)]
    except KeyError:
        raise ValueError(f"no transition from {state} on {event}") from None
