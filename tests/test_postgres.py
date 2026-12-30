"""Against PostgreSQL after `alembic upgrade head` (ci.yml). SQLite does not enforce column sizes or
keep time zones, so these run the code paths that write the most varied data."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import func, select, text

from claimmend import audit, db, runtime
from claimmend.config import get_settings
from claimmend.models import AuditEntry, ClaimCase, Proposal

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(
        not os.environ.get("CLAIMMEND_DATABASE_URL", "").startswith("postgresql"),
        reason="needs CLAIMMEND_DATABASE_URL pointing at PostgreSQL",
    ),
]


@pytest.fixture
def pg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("CLAIMMEND_DEMO_MODE", "true")
    monkeypatch.setenv("CLAIMMEND_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CLAIMMEND_HIS_INBOX", str(tmp_path / "his" / "outbox"))
    monkeypatch.setenv("CLAIMMEND_HIS_STAGING", str(tmp_path / "his" / "staging"))
    for cached in (get_settings, db.engine, db._factory):
        cached.cache_clear()
    with db.session_scope() as session:
        tables = ", ".join(
            t
            for t in session.execute(
                text(
                    "SELECT string_agg(quote_ident(tablename), ', ') FROM pg_tables "
                    "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
                )
            ).scalars()
            if t
        )
        session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield
    db.engine().dispose()
    for cached in (get_settings, db.engine, db._factory):
        cached.cache_clear()


def test_demo_seed_runs_on_postgres_with_a_valid_chain(pg: None) -> None:
    from simulator.seed import seed

    result = seed(days=14, idle_days=3)
    assert result["claims"] > 20
    with db.session_scope() as session:
        assert session.scalar(select(func.count()).select_from(ClaimCase)) > 0
        assert session.scalar(select(func.count()).select_from(Proposal).where(Proposal.status == "pending"))
        report = audit.verify_chain(session)
        assert report.ok, report
        assert report.checked == session.scalar(select(func.count()).select_from(AuditEntry))
        assert runtime.now(session).tzinfo is not None


def test_sealed_audit_rows_cannot_be_changed_or_deleted(pg: None) -> None:
    import sqlalchemy.exc

    with db.session_scope() as session:
        audit.record(session, actor="system", event="probe", entity="test", entity_id=1)
    with db.session_scope() as session:  # sealed right after the commit above
        row = session.execute(select(AuditEntry).where(AuditEntry.event == "probe")).scalar_one()
        assert row.seq is not None and row.hash is not None
    for statement in (
        "UPDATE audit_log SET actor = 'someone' WHERE event = 'probe'",
        "DELETE FROM audit_log WHERE event = 'probe'",
    ):
        with pytest.raises(sqlalchemy.exc.DBAPIError, match="append-only"), db.session_scope() as session:
            session.execute(text(statement))


def test_two_owners_approving_at_once_execute_exactly_once(pg: None) -> None:
    """Two-person approvals given at the same moment: the row lock makes the second see the first."""
    import threading

    from claimmend.approvals import decide
    from claimmend.models import User
    from claimmend.services import build_services
    from simulator.seed import seed

    seed(days=7, idle_days=2)
    with db.session_scope() as session:
        session.add_all([User(username=n, password_hash="-", role="owner") for n in ("owner1", "owner2")])
        target = (
            session.execute(
                select(Proposal)
                .where(Proposal.status == "pending", Proposal.action_type != "send_doctor_query")
                .order_by(Proposal.id)
            )
            .scalars()
            .first()
        )
        assert target is not None
        target.approvals_needed, target.approver_role = 2, "owner"
        target_id = target.id

    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def approve(username: str) -> None:
        try:
            with db.session_scope() as session:
                svc = build_services(session)
                user = session.execute(select(User).where(User.username == username)).scalar_one()
                proposal = session.get(Proposal, target_id)
                barrier.wait(timeout=10)
                decide(svc, proposal, user, approve=True)
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=approve, args=(name,)) for name in ("owner1", "owner2")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not errors, errors
    with db.session_scope() as session:
        proposal = session.get(Proposal, target_id)
        assert proposal is not None and proposal.status not in {"pending", "approved"}, proposal.status
        assert len(proposal.approvals) == 2
        assert audit.verify_chain(session).ok
