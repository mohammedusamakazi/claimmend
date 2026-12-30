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
