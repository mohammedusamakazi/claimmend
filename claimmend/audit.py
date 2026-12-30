"""Hash-chained, append-only audit log.

Every inbound item, model call, proposal, policy decision, human decision and executed action is
written here, in the same transaction as the change it describes. Personal data is masked before it
is written (see claimmend/privacy.py).

Rows are written unsealed: no lock is held while a transaction does slow work (a model call). Right
after each commit, `seal` gives the new rows the next sequence numbers and chains them:
hash = sha256(prev_hash + canonical JSON of the row, including its sequence number). Sealing takes a
short PostgreSQL advisory lock, so the chain never forks. Editing a sealed row, or deleting one before
the newest, breaks the chain from that point, and `verify_chain` reports where. In PostgreSQL a
trigger refuses UPDATE of sealed rows and every DELETE (migration 0002).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from claimmend.keys import fit
from claimmend.models import AuditEntry
from claimmend.privacy import mask_payload

GENESIS = "0" * 64
_LOCK_ID = 7_320_001  # advisory lock that serialises appends so the chain never forks


def _canonical(entry: dict[str, Any]) -> str:
    return json.dumps(entry, sort_keys=True, separators=(",", ":"), default=str)


def compute_hash(
    prev_hash: str,
    seq: int,
    ts: datetime,
    actor: str,
    event: str,
    entity: str,
    entity_id: str,
    data: dict[str, Any],
) -> str:
    body = _canonical(
        {
            "seq": seq,
            # Rows are written in UTC; a database that drops the zone on read (SQLite) gives it back.
            "ts": (ts if ts.tzinfo else ts.replace(tzinfo=UTC)).astimezone(UTC).isoformat(),
            "actor": actor,
            "event": event,
            "entity": entity,
            "entity_id": entity_id,
            "data": data,
        }
    )
    return hashlib.sha256((prev_hash + body).encode("utf-8")).hexdigest()


def record(
    session: Session,
    *,
    actor: str,
    event: str,
    entity: str,
    entity_id: object,
    data: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> AuditEntry:
    ts = (now or datetime.now(UTC)).astimezone(UTC)
    masked = json.loads(_canonical(mask_payload(data or {})))
    actor, entity_id = fit(actor, 64), fit(str(entity_id), 64)  # hash exactly what is stored
    entry = AuditEntry(
        ts=ts, actor=actor, event=event, entity=entity, entity_id=entity_id, data=masked
    )  # sealed (seq, prev_hash, hash) after commit
    session.add(entry)
    session.flush()
    return entry


def seal(session: Session) -> int:
    """Chain every committed, unsealed row. Call in a short transaction right after a commit."""
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": _LOCK_ID})
    pending = (
        session.execute(select(AuditEntry).where(AuditEntry.seq.is_(None)).order_by(AuditEntry.id))
        .scalars()
        .all()
    )
    if not pending:
        return 0
    last = session.execute(
        select(AuditEntry.seq, AuditEntry.hash)
        .where(AuditEntry.seq.is_not(None))
        .order_by(AuditEntry.seq.desc())
        .limit(1)
    ).first()
    seq: int = int(last[0] or 0) if last else 0
    prev_hash: str = str(last[1]) if last else GENESIS
    for row in pending:
        seq += 1
        digest = compute_hash(
            prev_hash, seq, row.ts, row.actor, row.event, row.entity, row.entity_id, row.data
        )
        row.seq, row.prev_hash, row.hash = seq, prev_hash, digest
        prev_hash = digest
    session.flush()
    return len(pending)


@dataclass(frozen=True)
class ChainReport:
    ok: bool
    checked: int
    first_bad_id: int | None = None
    reason: str = ""
    unsealed: int = 0


def verify_chain(session: Session, batch: int = 1000) -> ChainReport:
    seal(session)
    unsealed = session.execute(select(func.count(AuditEntry.id)).where(AuditEntry.seq.is_(None))).scalar_one()
    prev_hash = GENESIS
    checked = 0
    last_seq = 0
    while True:
        rows = (
            session.execute(
                select(AuditEntry).where(AuditEntry.seq > last_seq).order_by(AuditEntry.seq).limit(batch)
            )
            .scalars()
            .all()
        )
        if not rows:
            return ChainReport(ok=True, checked=checked, unsealed=unsealed)
        for row in rows:
            assert row.seq is not None
            if row.seq != last_seq + 1:
                return ChainReport(False, checked, row.id, "a row is missing before this one")
            if row.prev_hash != prev_hash:
                return ChainReport(False, checked, row.id, "previous hash does not match")
            expected = compute_hash(
                row.prev_hash or "",
                row.seq,
                row.ts,
                row.actor,
                row.event,
                row.entity,
                row.entity_id,
                row.data,
            )
            if expected != row.hash:
                return ChainReport(False, checked, row.id, "row content was changed")
            prev_hash = row.hash or ""
            checked += 1
            last_seq = row.seq
