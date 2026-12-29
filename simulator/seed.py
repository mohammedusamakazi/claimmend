"""Fill a demo installation with three weeks of synthetic clinic work.

    python -m simulator.seed            # inside the app container, demo mode only

Plays the simulated month (simulator.month) for this installation's clinic into its own database:
claims and notes arrive from the simulated HIS, people approve and send, insurers answer. People stop
acting four days before the end, so the review app opens with full queues: checks waiting for
approval, doctor queries, rejections triaged with drafted fixes. The demo clock is then set to the
morning after the last day played.

Seeding uses a stub model that finds nothing in free text (rules and section headings still work);
work that arrives later is read by the configured local model.
"""

from __future__ import annotations

import argparse
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from claimmend import runtime
from claimmend.ai import ModelRouter
from claimmend.api.deps import passwords
from claimmend.config import get_settings
from claimmend.db import session_scope
from claimmend.models import ClaimCase, User
from claimmend.services import build_services
from evals.triage import FindsNothing
from simulator.month import _at, build_month, run_claimmend

DEMO_USERS = {"billing": "billing", "coder": "coder"}  # username: role


def seed(days: int = 24, idle_days: int = 4, seed_value: int = 31) -> dict[str, int]:
    settings = get_settings()
    if not settings.demo_mode:
        raise SystemExit("refusing to seed: CLAIMMEND_DEMO_MODE is not true")
    clinic = settings.profile.removeprefix("muk-")
    month, history = build_month(seed_value)
    start = min(s.visit.claim.service_date() for s in month)
    until = start + timedelta(days=days - 1)
    with session_scope() as session:
        if session.execute(select(ClaimCase.id).limit(1)).first():
            raise SystemExit("refusing to seed: the database already holds claims")
        demo_password = settings.owner_password.get_secret_value() or "demo-password-not-for-production"
        for username, role in DEMO_USERS.items():
            if session.execute(select(User).where(User.username == username)).scalar_one_or_none() is None:
                session.add(User(username=username, role=role, password_hash=passwords.hash(demo_password)))
        session.flush()
        svc = build_services(session, now=_at(start, 8))
        svc.router = ModelRouter(FindsNothing(), "stub", session=session, now=svc.now)
        arm = run_claimmend(
            month,
            history,
            Path(settings.data_dir),
            services={clinic: svc},
            until=until,
            people_until=until - timedelta(days=idle_days),
        )
        target = _at(until + timedelta(days=1), 9)
        runtime.advance_clock(session, (target - runtime.now(session)).total_seconds(), "system:seed")
    return {"claims": arm.claims, "days": days, **arm.extra.get("activity", {})}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=24)
    parser.add_argument("--idle-days", type=int, default=4)
    args = parser.parse_args()
    print(seed(args.days, args.idle_days))


if __name__ == "__main__":
    main()
