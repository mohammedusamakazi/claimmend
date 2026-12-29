"""The demo seed fills an installation's own database and leaves work in the queues."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import func, select

from claimmend import audit, db, runtime
from claimmend.config import get_settings
from claimmend.models import Base, ClaimCase, Proposal


@pytest.fixture
def demo_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("CLAIMMEND_DATABASE_URL", f"sqlite+pysqlite:///{tmp_path / 'demo.db'}")
    monkeypatch.setenv("CLAIMMEND_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CLAIMMEND_HIS_INBOX", str(tmp_path / "his" / "outbox"))
    monkeypatch.setenv("CLAIMMEND_HIS_STAGING", str(tmp_path / "his" / "staging"))
    monkeypatch.setenv("CLAIMMEND_DEMO_MODE", "true")
    for cached in (get_settings, db.engine, db._factory):
        cached.cache_clear()
    Base.metadata.create_all(db.engine())
    yield tmp_path
    db.engine().dispose()
    for cached in (get_settings, db.engine, db._factory):
        cached.cache_clear()


def test_seed_leaves_queues_and_a_valid_audit_chain(demo_db: Path) -> None:
    from simulator.seed import seed

    result = seed(days=12, idle_days=3)
    assert result["claims"] > 20
    with db.session_scope() as session:
        pending = session.scalar(
            select(func.count()).select_from(Proposal).where(Proposal.status == "pending")
        )
        assert pending and pending > 0
        assert session.scalar(select(func.count()).select_from(ClaimCase)) > result["claims"]
        assert audit.verify_chain(session).ok
        assert runtime.now(session).year == 2026
    with pytest.raises(SystemExit, match="already holds claims"):
        seed(days=12)


def test_seed_refuses_outside_demo_mode(demo_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from simulator.seed import seed

    monkeypatch.setenv("CLAIMMEND_DEMO_MODE", "false")
    get_settings.cache_clear()
    with pytest.raises(SystemExit, match="not true"):
        seed()
