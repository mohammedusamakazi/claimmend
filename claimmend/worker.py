"""Background worker: reads the HIS, runs queued jobs, re-evaluates deferred proposals.

Run with `python -m claimmend.worker`. Several workers can run at once; jobs are claimed with
SKIP LOCKED. `--once` runs a single pass (used by tests and the simulated month).
"""

from __future__ import annotations

import argparse
import os
import time
import traceback
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

import structlog
from sqlalchemy.orm import Session

from claimmend import audit, jobs
from claimmend.db import session_scope
from claimmend.domain.actions import Escalate
from claimmend.intake import IntakeError, poll_his, run_job
from claimmend.models import Job
from claimmend.proposals import propose, reevaluate_deferred
from claimmend.services import Services, build_services

log = structlog.get_logger()
SessionScope = Callable[[], AbstractContextManager[Session]]


def run_once(
    scope: SessionScope = session_scope, services: Callable[[Session], Services] = build_services
) -> int:
    """One pass. Each step and each job runs in its own transaction, so one failure blocks nothing."""
    done = 0
    with scope() as session:
        try:
            done += poll_his(services(session))["processed"]
        except IntakeError as exc:
            log.warning("his_poll_failed", error=str(exc))
    with scope() as session:
        done += reevaluate_deferred(services(session))
    while True:
        with scope() as session:
            svc = services(session)
            claimed = jobs.claim(session, svc.now, limit=1)
            if not claimed:
                break
            job_id, attempt = claimed[0].id, claimed[0].attempts
        with scope() as session:
            svc = services(session)
            job = jobs.start(session, job_id, attempt)
            if job is None:
                continue
            if jobs.attempts_used_up(job):
                log.error("job_abandoned", job=job.id, kind=job.kind, attempts=attempt - 1)
                jobs.fail(job, "the worker stopped during every attempt", svc.now)
                _escalate_failed(svc, job)
                continue
            try:
                with session.begin_nested():
                    run_job(svc, job.kind, job.payload)
                jobs.complete(job)
                done += 1
            except Exception as exc:  # any failure: record, retry later, then hand to a person
                log.error(
                    "job_failed",
                    job=job.id,
                    kind=job.kind,
                    error=str(exc),
                    trace=traceback.format_exc(limit=5),
                )
                if not jobs.fail(job, str(exc), svc.now):
                    _escalate_failed(svc, job)
    return done


def _escalate_failed(svc: Services, job: Job) -> None:
    audit.record(
        svc.session,
        actor="system",
        event="job_failed",
        entity="job",
        entity_id=job.id,
        data={"kind": job.kind, "error": job.last_error},
        now=svc.now,
    )
    case_id = job.payload.get("case_id")
    if case_id is not None:
        propose(
            svc,
            Escalate(case_id=int(case_id), reason=f"{job.kind} failed after retries"),
            key=f"escalate:job:{job.id}",
            source="rules",
            rationale="processing failed after retries",
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=float, default=30.0)
    args = parser.parse_args()
    if args.once:
        run_once()
        return
    heartbeat = Path(os.environ.get("CLAIMMEND_HEARTBEAT", "/tmp/worker-heartbeat"))
    while True:
        try:
            run_once()
            heartbeat.touch()  # the container health check reads this file's age
        except Exception as exc:  # keep the worker alive; the next pass retries
            log.error("worker_pass_failed", error=str(exc))
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
