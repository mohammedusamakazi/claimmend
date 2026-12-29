"""The worker pass: HIS poll, notes that arrive before their claim, queued re-checks."""

from __future__ import annotations

import json
from contextlib import contextmanager

from claimmend import jobs
from claimmend.fhir.build import claim_bundle
from claimmend.models import ClaimCase, Job
from claimmend.worker import run_once


def test_note_waits_for_its_claim_then_both_are_processed(svc, visits) -> None:
    visit = next(v for v in visits if v.clinic == "family" and v.claim.coverage.payer_license != "DEMO-INS-X")
    outbox = svc.settings.his_inbox

    @contextmanager
    def scope():
        yield svc.session

    (outbox / "notes").mkdir(parents=True)
    (outbox / "notes" / f"{visit.note.encounter_id}.txt").write_text(visit.note.text, encoding="utf-8")
    run_once(scope, lambda _: svc)
    assert svc.session.query(ClaimCase).count() == 0
    assert (outbox / "notes" / f"{visit.note.encounter_id}.txt").exists(), "kept for the next pass"

    (outbox / "claims").mkdir()
    (outbox / "claims" / "c.json").write_text(json.dumps(claim_bundle(visit.claim)), encoding="utf-8")
    run_once(scope, lambda _: svc)
    run_once(scope, lambda _: svc)  # the note is read on the pass after its claim
    case = svc.session.query(ClaimCase).one()
    assert case.note_text == visit.note.text

    jobs.enqueue(svc.session, "check_case", {"case_id": case.id}, svc.now, dedupe_key="recheck-1")
    run_once(scope, lambda _: svc)
    assert svc.session.query(Job).one().status == "done"
