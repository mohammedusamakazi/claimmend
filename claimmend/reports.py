"""Reports for the owner: the rejection X-ray and the time ClaimMend saved.

Everything is computed from the database: cases, insurer responses, proposals and messages. Skipped
payers appear only as a count.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from claimmend.config import ClinicProfile
from claimmend.models import ClaimCase, LearnedRule, Message, Proposal, Response


def summary(session: Session, profile: ClinicProfile, now: datetime, days: int = 30) -> dict[str, Any]:
    since = now - timedelta(days=days)
    cases = list(session.execute(select(ClaimCase).where(ClaimCase.created_at >= since)).scalars())
    work = [c for c in cases if c.state != "skipped_payer"]
    ids = {c.id for c in work}
    responses = [
        r for r in session.execute(select(Response).order_by(Response.id)).scalars() if r.case_id in ids
    ]
    first: dict[int, Response] = {}
    for r in responses:
        first.setdefault(r.case_id, r)
    by_case = {c.id: c for c in work}

    reasons: Counter[str] = Counter()
    reason_value: defaultdict[str, Decimal] = defaultdict(Decimal)
    by_payer: defaultdict[str, Counter[str]] = defaultdict(Counter)
    by_doctor: Counter[str] = Counter()
    predicted = missed = 0
    for case_id, r in first.items():
        case = by_case[case_id]
        by_payer[case.payer_license]["responses"] += 1
        if r.outcome == "approved":
            by_payer[case.payer_license]["accepted"] += 1
            continue
        lost = case.total - (r.benefit or Decimal(0))
        for code in r.reason_codes:
            reasons[code] += 1
            reason_value[code] += lost / max(len(r.reason_codes), 1)
            by_doctor[case.doctor_license] += 1
            if code in (case.predicted_reasons or []):
                predicted += 1
            else:
                missed += 1

    proposals = [
        p
        for p in session.execute(select(Proposal).where(Proposal.created_at >= since)).scalars()
        if p.case_id in ids
    ]
    executed = Counter(p.action_type for p in proposals if p.status == "executed")
    minutes = sum(profile.minutes_saved.get(kind, 0) * n for kind, n in executed.items())
    queries = [
        m
        for m in session.execute(select(Message).where(Message.created_at >= since)).scalars()
        if m.direction == "out" and m.case_id in ids
    ]
    answered = sum(1 for m in queries if (c := by_case.get(m.case_id or 0)) and c.state != "waiting_doctor")
    learned = Counter(r.status for r in session.execute(select(LearnedRule)).scalars())
    accepted = sum(1 for r in first.values() if r.outcome == "approved")
    return {
        "days": days,
        "claims": len(work),
        "skipped_payer": len(cases) - len(work),
        "states": dict(Counter(c.state for c in work)),
        "value_sar": str(sum((c.total for c in work), Decimal(0))),
        "paid_sar": str(sum((c.paid or Decimal(0) for c in work), Decimal(0))),
        "first_pass": {
            "responses": len(first),
            "accepted": accepted,
            "acceptance": round(accepted / len(first), 4) if first else None,
        },
        "rejections": [
            {"reason": code, "count": n, "value_sar": str(reason_value[code].quantize(Decimal("0.01")))}
            for code, n in reasons.most_common()
        ],
        "by_payer": {k: dict(v) for k, v in sorted(by_payer.items())},
        "rejections_by_doctor": dict(by_doctor.most_common(10)),
        "predicted_before_sending": predicted,
        "missed_by_rules": missed,
        "actions_executed": dict(executed),
        "staff_minutes_saved": int(minutes),
        "doctor_queries": {"sent": len(queries), "answered": answered},
        "learned_rules": dict(learned),
    }
