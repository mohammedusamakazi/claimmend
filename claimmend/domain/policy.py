"""Policy engine: the code-enforced gate between a proposal and anything happening.

The model never decides whether something happens. It (or a rule) proposes; this module decides from
facts the system holds (payer allow-list, kill switch, autonomy, case state, doctor-query limits,
value change) and returns reasons that are written to the audit log.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal
from enum import StrEnum

from claimmend.domain.actions import (
    CLAIM_CHANGES,
    OUTBOUND_ACTIONS,
    Action,
    ApplyClaimFix,
    Autonomy,
    Tier,
    tier_of,
)
from claimmend.domain.cases import ACTIVE_STATES, CaseState
from claimmend.fixes import CODER_FIXES


class Outcome(StrEnum):
    ALLOW = "allow"  # execute now
    APPROVE = "approve"  # review queue (one or two people)
    DEFER = "defer"  # allowed, but not now (quiet hours, clinic session, daily cap)
    SHADOW = "shadow"  # record only (autonomy level 0)
    DENY = "deny"  # never execute


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    reasons: tuple[str, ...]
    retry_at: datetime | None = None
    approver_role: str | None = None
    approvals_needed: int = 0


@dataclass
class PolicyContext:
    now_local: datetime
    kill_switch: bool
    payer_allowed: bool
    autonomy: Autonomy
    case_state: CaseState
    confidence: float | None = None
    grounded: bool = True  # every quote the proposal relies on exists in the source
    doctor_opted_in: bool = True
    queries_to_doctor_today: int = 0
    max_queries_per_doctor: int = 6
    quiet_hours: tuple[int, int] = (21, 8)
    clinic_sessions: tuple[tuple[int, int], ...] = ()
    min_confidence: float = 0.85


def _in_window(hour: int, window: tuple[int, int]) -> bool:
    start, end = window
    return hour >= start or hour < end if start > end else start <= hour < end


def _next_free_time(now: datetime, ctx: PolicyContext) -> datetime:
    """The next hour that is outside quiet hours and outside clinic sessions."""
    candidate = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    for _ in range(48):
        hour = candidate.hour
        if not _in_window(hour, ctx.quiet_hours) and not any(
            _in_window(hour, s) for s in ctx.clinic_sessions
        ):
            return candidate
        candidate += timedelta(hours=1)
    return datetime.combine(now.date() + timedelta(days=1), time(13), tzinfo=now.tzinfo)


def evaluate(action: Action, ctx: PolicyContext) -> Decision:
    tier = tier_of(action)

    # 1. Hard stops, before anything else, for every tier.
    if not ctx.payer_allowed:
        return Decision(Outcome.DENY, ("payer is not on the allow-list",))
    if not ctx.grounded:
        return Decision(Outcome.DENY, ("a quote the proposal relies on is not in the source",))

    # 2. Drafts and escalations stay inside ClaimMend: always allowed.
    if tier is Tier.INTERNAL:
        return Decision(Outcome.ALLOW, ("internal action; nothing leaves the system",))

    if ctx.kill_switch:
        return Decision(Outcome.DENY, ("kill switch is on",))
    if action.type in CLAIM_CHANGES | OUTBOUND_ACTIONS and ctx.case_state not in ACTIVE_STATES:
        return Decision(Outcome.DENY, (f"case is {ctx.case_state}",))
    if action.type in OUTBOUND_ACTIONS and not ctx.doctor_opted_in:
        return Decision(Outcome.DENY, ("doctor has not agreed to receive queries on this channel",))

    # 3. Shadow mode: record the proposal, never act.
    if ctx.autonomy is Autonomy.SHADOW:
        return Decision(Outcome.SHADOW, ("autonomy level 0 (shadow mode)",))

    # 4. Who must approve.
    if tier is Tier.TWO_PERSON:
        delta = action.value_delta if isinstance(action, ApplyClaimFix) else Decimal("0")
        return Decision(
            Outcome.APPROVE,
            (f"raises the claim by SAR {delta}; two people must approve",),
            approver_role="owner",
            approvals_needed=2,
        )
    reasons: list[str] = []
    if tier is Tier.APPROVAL:
        reasons.append("claim changes always need a person in this version")
    if ctx.autonomy is Autonomy.SUGGEST:
        reasons.append("autonomy level 1 (suggest)")
    if ctx.confidence is not None and ctx.confidence < ctx.min_confidence:
        reasons.append(f"confidence {ctx.confidence:.2f} below {ctx.min_confidence:.2f}")
    role = "coder" if isinstance(action, ApplyClaimFix) and action.fix.kind in CODER_FIXES else "billing"

    # 5. Doctor-query limits apply even to approved queries, so check them before queueing.
    if action.type in OUTBOUND_ACTIONS:
        if ctx.queries_to_doctor_today >= ctx.max_queries_per_doctor:
            tomorrow = datetime.combine(
                ctx.now_local.date() + timedelta(days=1), time(8), tzinfo=ctx.now_local.tzinfo
            )
            return Decision(Outcome.DEFER, ("daily query limit for this doctor reached",), retry_at=tomorrow)
        hour = ctx.now_local.hour
        busy = _in_window(hour, ctx.quiet_hours) or any(_in_window(hour, s) for s in ctx.clinic_sessions)
        if busy and not reasons:
            return Decision(
                Outcome.DEFER,
                ("quiet hours or clinic session",),
                retry_at=_next_free_time(ctx.now_local, ctx),
            )

    if reasons:
        return Decision(Outcome.APPROVE, tuple(reasons), approver_role=role, approvals_needed=1)
    return Decision(Outcome.ALLOW, ("low-risk action within limits at autonomy level 2",))


def at_execution(action: Action, ctx: PolicyContext) -> Decision:
    """The gate again, at the moment an approved proposal would take effect.

    An approval answers "should this happen?"; it does not suspend the rules. Between approval and
    execution the payer may leave the allow-list, the kill switch may be thrown, the case may move
    on, the owner may lower autonomy to shadow, and a doctor query may fall in quiet hours or over
    the day's cap. ALLOW means run now; DEFER means run at `retry_at` without asking again; DENY means
    never.
    """
    tier = tier_of(action)
    if not ctx.payer_allowed:
        return Decision(Outcome.DENY, ("payer is not on the allow-list",))
    if not ctx.grounded:
        return Decision(Outcome.DENY, ("a quote the proposal relies on is not in the source",))
    if tier is Tier.INTERNAL:
        return Decision(Outcome.ALLOW, ("internal action",))
    if ctx.kill_switch:
        return Decision(Outcome.DENY, ("kill switch is on",))
    if action.type in CLAIM_CHANGES | OUTBOUND_ACTIONS and ctx.case_state not in ACTIVE_STATES:
        return Decision(Outcome.DENY, (f"case is {ctx.case_state}",))
    if ctx.autonomy is Autonomy.SHADOW:
        return Decision(Outcome.DENY, ("autonomy lowered to shadow after approval",))
    if action.type in OUTBOUND_ACTIONS:
        if not ctx.doctor_opted_in:
            return Decision(Outcome.DENY, ("doctor has not agreed to receive queries on this channel",))
        if ctx.queries_to_doctor_today >= ctx.max_queries_per_doctor:
            tomorrow = datetime.combine(
                ctx.now_local.date() + timedelta(days=1), time(8), tzinfo=ctx.now_local.tzinfo
            )
            return Decision(Outcome.DEFER, ("daily query limit for this doctor reached",), retry_at=tomorrow)
        hour = ctx.now_local.hour
        if _in_window(hour, ctx.quiet_hours) or any(_in_window(hour, s) for s in ctx.clinic_sessions):
            return Decision(
                Outcome.DEFER,
                ("quiet hours or clinic session",),
                retry_at=_next_free_time(ctx.now_local, ctx),
            )
    return Decision(Outcome.ALLOW, ("approved; limits hold now",))
