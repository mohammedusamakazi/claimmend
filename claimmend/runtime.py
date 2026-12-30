"""Runtime switches stored in the database: kill switch, autonomy per action type, demo clock.

These are owner decisions, so changing one writes an audit entry.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from claimmend import audit
from claimmend.config import ClinicProfile, get_settings
from claimmend.domain.actions import TIERS, Autonomy, Tier, effective_autonomy
from claimmend.models import Setting

KILL_SWITCH = "kill_switch"
AUTONOMY = "autonomy"
CLOCK_OFFSET = "clock_offset_seconds"


def _get(session: Session, key: str) -> dict[str, Any] | None:
    row = session.get(Setting, key)
    return row.value if row else None


def _put(session: Session, key: str, value: dict[str, Any]) -> None:
    row = session.get(Setting, key)
    if row:
        row.value = value
    else:
        session.add(Setting(key=key, value=value))
    session.flush()


def setting(session: Session, key: str) -> dict[str, Any] | None:
    return _get(session, key)


def put_setting(session: Session, key: str, value: dict[str, Any]) -> None:
    _put(session, key, value)


def now(session: Session) -> datetime:
    """Current time in UTC. In demo mode an offset lets the simulator play a month in minutes."""
    current = datetime.now(UTC)
    if get_settings().demo_mode:
        stored = _get(session, CLOCK_OFFSET)
        if stored:
            current += timedelta(seconds=float(stored["seconds"]))
    return current


def local(moment: datetime) -> datetime:
    return moment.astimezone(ZoneInfo(get_settings().timezone))


def advance_clock(session: Session, seconds: float, actor: str) -> datetime:
    if not get_settings().demo_mode:
        raise PermissionError("the clock can only be moved in demo mode")
    stored = _get(session, CLOCK_OFFSET) or {"seconds": 0}
    _put(session, CLOCK_OFFSET, {"seconds": float(stored["seconds"]) + seconds})
    moved = now(session)
    audit.record(
        session,
        actor=actor,
        event="demo_clock_advanced",
        entity="clock",
        entity_id="demo",
        data={"seconds": seconds, "now": moved.isoformat()},
        now=moved,
    )
    return moved


def kill_switch_on(session: Session) -> bool:
    stored = _get(session, KILL_SWITCH)
    return bool(stored and stored.get("on"))


def set_kill_switch(session: Session, on: bool, actor: str, at: datetime) -> None:
    _put(session, KILL_SWITCH, {"on": on})
    audit.record(
        session,
        actor=actor,
        event="kill_switch",
        entity="setting",
        entity_id=KILL_SWITCH,
        data={"on": on},
        now=at,
    )


def autonomy_levels(session: Session, profile: ClinicProfile) -> dict[str, Autonomy]:
    """Profile defaults, overridden by the owner's runtime choices, capped per action in code."""
    stored = (_get(session, AUTONOMY) or {}).get("levels", {})
    levels: dict[str, Autonomy] = {}
    for action_type, tier in TIERS.items():
        if tier is Tier.INTERNAL:
            levels[action_type] = Autonomy.ACT
            continue
        configured = int(stored.get(action_type, profile.autonomy.get(action_type, 0)))
        levels[action_type] = effective_autonomy(action_type, configured)
    return levels


def set_autonomy(session: Session, action_type: str, level: int, actor: str, at: datetime) -> Autonomy:
    if action_type not in TIERS or TIERS[action_type] is Tier.INTERNAL:
        raise ValueError(f"autonomy cannot be set for {action_type}")
    applied = effective_autonomy(action_type, level)
    stored = _get(session, AUTONOMY) or {"levels": {}}
    stored["levels"][action_type] = int(applied)
    _put(session, AUTONOMY, stored)
    audit.record(
        session,
        actor=actor,
        event="autonomy_changed",
        entity="setting",
        entity_id=action_type,
        data={"requested": level, "applied": int(applied)},
        now=at,
    )
    return applied
