"""A worker can die at any moment; its job must not, and must not run twice. Row locks need PostgreSQL."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from claimmend import jobs, worker
from claimmend.db import session_scope
from claimmend.models import AuditEntry, ClaimCase, Job, Proposal
from tests.test_postgres import pg  # noqa: F401  (fixture: an empty database)

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("pg")]

# A separate process, killed with SIGKILL halfway through a job: no exception handler runs.
KILLED_MID_JOB = """
import os, signal
from claimmend import worker
worker.run_job = lambda *args: os.kill(os.getpid(), signal.SIGKILL)
worker.run_once()
"""


@pytest.fixture
def handled(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """The jobs a healthy worker processed."""
    seen: list[dict] = []
    monkeypatch.setattr(worker, "run_job", lambda svc, kind, payload: seen.append(payload))
    return seen


def add_job(**fields) -> int:
    with session_scope() as session:
        job = Job(kind="check_case", run_at=datetime.now(UTC) - timedelta(hours=1), **fields)
        session.add(job)
        session.flush()
        return job.id


def read_job(job_id: int) -> Job:
    with session_scope() as session:
        job = session.get(Job, job_id)
        assert job is not None
        return job


def kill_a_worker_mid_job() -> None:
    result = subprocess.run([sys.executable, "-c", KILLED_MID_JOB], timeout=60, env=os.environ)
    assert result.returncode == -signal.SIGKILL


def expire_lease(job_id: int) -> None:
    with session_scope() as session:
        job = session.get(Job, job_id)
        assert job is not None
        job.locked_until = datetime.now(UTC) - timedelta(seconds=1)


def test_a_job_whose_worker_was_killed_is_finished_by_the_next_one(handled) -> None:
    job_id = add_job(payload={"case_id": 1})
    kill_a_worker_mid_job()
    assert read_job(job_id).status == "running"

    expire_lease(job_id)
    worker.run_once()

    assert handled == [{"case_id": 1}]
    job = read_job(job_id)
    assert (job.status, job.attempts, job.locked_until) == ("done", 2, None)


class Tomorrow(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.now(tz) + timedelta(days=1)


def test_a_slow_job_is_not_run_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    job_id = add_job(payload={})
    runs: list[str] = []

    def slow(svc, kind, payload) -> None:
        runs.append(kind)
        if len(runs) == 1:
            monkeypatch.setattr(jobs, "datetime", Tomorrow)  # long after the lease ran out
            worker.run_once()  # a second worker looks for work while this one is still busy

    monkeypatch.setattr(worker, "run_job", slow)
    worker.run_once()
    assert runs == ["check_case"]
    assert read_job(job_id).status == "done"


def test_a_job_just_claimed_is_left_alone_even_if_the_demo_clock_jumps() -> None:
    job_id = add_job(payload={})
    with session_scope() as session:
        assert [job.id for job in jobs.claim(session, datetime.now(UTC))] == [job_id]
    with session_scope() as session:
        assert jobs.claim(session, datetime.now(UTC) + timedelta(days=30)) == []


def test_a_worker_that_lost_its_job_does_not_run_it() -> None:
    job_id = add_job(payload={}, status="running", attempts=2)
    with session_scope() as session:
        assert jobs.start(session, job_id, attempt=1) is None
        assert jobs.start(session, job_id, attempt=2) is not None


def test_a_job_that_kills_every_worker_stops_and_reaches_a_person(handled) -> None:
    with session_scope() as session:
        case = ClaimCase(
            claim_identifier="CRASH-1",
            encounter="E-1",
            patient_ref="P-1",
            payer_license="DEMO-INS-A",
            doctor_license="D-1",
            service_date=date(2026, 11, 1),
            state="checked",
            original_bundle={},
            bundle={},
        )
        session.add(case)
        session.flush()
        case_id = case.id
    job_id = add_job(payload={"case_id": case_id})
    for _ in range(jobs.MAX_ATTEMPTS):
        kill_a_worker_mid_job()
        expire_lease(job_id)
    worker.run_once()
    worker.run_once()

    assert handled == []
    assert read_job(job_id).status == "failed"
    with session_scope() as session:
        proposals = session.scalars(select(Proposal).where(Proposal.case_id == case_id)).all()
        assert [p.action_type for p in proposals] == ["escalate"]
        failures = select(func.count()).where(
            AuditEntry.event == "job_failed", AuditEntry.entity_id == str(job_id)
        )
        assert session.scalar(failures) == 1
