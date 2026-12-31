"""Guardrails at the moment of execution, stale proposals, leases, learned-rule versions, the sealed
audit chain and per-item intake commits (findings from the project review)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from claimmend import audit, jobs, runtime
from claimmend.domain.actions import CLAIM_CHANGES, MAX_AUTONOMY, TIERS, Autonomy, SendDoctorQuery, Tier
from claimmend.domain.cases import CaseEvent
from claimmend.executor import apply_event, execute
from claimmend.fhir.build import claim_bundle
from claimmend.keys import bundle_version
from claimmend.models import AuditEntry, Job, LearnedRule, Message, Proposal
from claimmend.proposals import reevaluate_deferred
from claimmend.triage import _upsert, decide_learned
from tests.conftest import NOW, make_case


def _listed(visits):
    return [v for v in visits if v.clinic == "family" and v.claim.coverage.payer_license != "DEMO-INS-X"]


def _approved_query(svc, case, key="k-q") -> Proposal:
    action = SendDoctorQuery(case_id=case.id, doctor_license=case.doctor_license, elements=["treatment-plan"])
    proposal = Proposal(
        case_id=case.id,
        action_type="send_doctor_query",
        payload=action.model_dump(mode="json"),
        source="notes",
        outcome="approve",
        status="approved",
        idempotency_key=key,
    )
    svc.session.add(proposal)
    svc.session.flush()
    return proposal


def _allow_queries(svc) -> None:
    runtime.set_autonomy(svc.session, "send_doctor_query", 1, "user:olga", svc.now)


# ---------------------------------------------------------------- the invariant the README states


def test_every_claim_change_needs_a_person_in_code() -> None:
    for action_type in CLAIM_CHANGES:
        assert MAX_AUTONOMY[action_type] <= Autonomy.SUGGEST, action_type
        assert TIERS[action_type] in {Tier.APPROVAL, Tier.TWO_PERSON}, action_type


def test_owner_cannot_raise_a_claim_change_to_act(svc) -> None:
    runtime.set_autonomy(svc.session, "attach_existing_document", 2, "user:olga", svc.now)
    assert runtime.autonomy_levels(svc.session, svc.profile)["attach_existing_document"] <= Autonomy.SUGGEST


# ---------------------------------------------------------------- policy again at execution


def test_approved_query_in_quiet_hours_waits_then_runs(svc, visits) -> None:
    _allow_queries(svc)
    case = make_case(svc, _listed(visits)[0])
    svc.now = NOW.replace(hour=19)  # 22:00 in Riyadh
    proposal = execute(svc, _approved_query(svc, case), "user:bea")
    assert proposal.status == "approved" and proposal.retry_at is not None
    assert not svc.session.query(Message).filter_by(case_id=case.id).all()
    svc.now = proposal.retry_at
    reevaluate_deferred(svc)
    assert proposal.status == "executed"


def test_approved_query_over_the_daily_cap_waits(svc, visits) -> None:
    _allow_queries(svc)
    case = make_case(svc, _listed(visits)[1])
    for _ in range(svc.profile.queries.max_per_doctor_per_day):
        svc.session.add(
            Message(doctor_license=case.doctor_license, direction="out", channel="inapp", created_at=svc.now)
        )
    svc.session.flush()
    proposal = execute(svc, _approved_query(svc, case, "k-cap"), "user:bea")
    assert proposal.status == "approved" and proposal.retry_at is not None


def test_kill_switch_after_approval_stops_execution(svc, visits) -> None:
    _allow_queries(svc)
    case = make_case(svc, _listed(visits)[2])
    proposal = _approved_query(svc, case, "k-kill")
    runtime.set_kill_switch(svc.session, True, "user:olga", svc.now)
    execute(svc, proposal, "user:bea")
    assert proposal.status == "denied" and "kill switch is on" in proposal.result["refused"]


def test_autonomy_lowered_to_shadow_after_approval_stops_execution(svc, visits) -> None:
    runtime.set_autonomy(svc.session, "send_doctor_query", 0, "user:olga", svc.now)
    case = make_case(svc, _listed(visits)[3])
    proposal = execute(svc, _approved_query(svc, case, "k-shadow"), "user:bea")
    assert proposal.status == "denied"


# ---------------------------------------------------------------- stale proposals


def test_fix_computed_on_an_older_claim_is_superseded(svc, visits) -> None:
    case = make_case(svc, _listed(visits)[4])
    proposal = Proposal(
        case_id=case.id,
        action_type="mark_ready",
        payload={"type": "mark_ready", "case_id": case.id},
        source="rules",
        outcome="approve",
        status="approved",
        idempotency_key="k-stale",
        bundle_version=bundle_version(case.bundle),
    )
    svc.session.add(proposal)
    svc.session.flush()
    newer = _listed(visits)[4].claim.model_copy(deep=True)
    newer.items[0].quantity += 1
    case.bundle = claim_bundle(newer)  # the HIS sent a changed claim
    execute(svc, proposal, "user:bea")
    assert proposal.status == "superseded"


def test_open_proposals_end_when_the_case_closes(svc, visits) -> None:
    case = make_case(svc, _listed(visits)[5], state="approved")
    pending = _approved_query(svc, case, "k-open")
    pending.status = "pending"
    apply_event(svc, case, CaseEvent.CLOSE, "system")
    assert case.state == "closed" and pending.status == "superseded"


# ---------------------------------------------------------------- messages, jobs, learned rules


def test_one_message_per_proposal_whatever_the_channel(svc, visits) -> None:
    _allow_queries(svc)
    case = make_case(svc, _listed(visits)[6])
    proposal = execute(svc, _approved_query(svc, case, "k-once"), "user:bea")
    assert proposal.status == "executed"
    proposal.status = "approved"  # as if a retry ran after a lost commit
    execute(svc, proposal, "user:bea")
    assert svc.session.query(Message).filter_by(case_id=case.id).count() == 1


def test_a_job_whose_worker_died_is_taken_again(svc) -> None:
    job = Job(
        kind="check_case",
        payload={},
        run_at=NOW - timedelta(hours=1),
        status="running",
        attempts=1,
        locked_until=datetime.now(UTC) - timedelta(minutes=1),
    )
    svc.session.add(job)
    svc.session.flush()
    assert [j.id for j in jobs.claim(svc.session, NOW)] == [job.id]
    assert job.attempts == 2 and job.locked_until > datetime.now(UTC)


def test_a_running_job_inside_its_lease_is_left_alone(svc) -> None:
    svc.session.add(
        Job(
            kind="check_case",
            payload={},
            run_at=NOW,
            status="running",
            locked_until=datetime.now(UTC) + timedelta(minutes=5),
        )
    )
    svc.session.flush()
    assert jobs.claim(svc.session, NOW) == []


def test_approved_learned_rule_keeps_applying_while_a_wider_one_waits(svc) -> None:
    from claimmend.intake import learned_params

    rule = LearnedRule(
        payer_license="DEMO-INS-A",
        rule_id="SA-FOLLOWUP",
        definition={"params": {"days": 14}},
        approved_definition={"params": {"days": 14}},
        evidence_cases=[1, 2],
        status="approved",
        created_at=NOW,
    )
    svc.session.add(rule)
    svc.session.flush()
    _upsert(svc, "DEMO-INS-A", "SA-FOLLOWUP", lambda p: {"days": 21}, 3, "a later gap")
    assert rule.status == "proposed" and rule.definition["params"] == {"days": 21}
    assert learned_params(svc, "DEMO-INS-A")["SA-FOLLOWUP"] == {"days": 14}
    decide_learned(svc, rule, approve=False, actor="user:olga", decided_by=None)
    assert rule.status == "approved"
    assert learned_params(svc, "DEMO-INS-A")["SA-FOLLOWUP"] == {"days": 14}


# ---------------------------------------------------------------- the sealed audit chain


def test_audit_rows_are_sealed_in_order_and_verified(svc) -> None:
    for i in range(3):
        audit.record(svc.session, actor="system", event=f"e{i}", entity="x", entity_id=i, now=NOW)
    assert svc.session.query(AuditEntry).filter(AuditEntry.seq.is_(None)).count() == 3
    assert audit.seal(svc.session) == 3
    report = audit.verify_chain(svc.session)
    assert report.ok and report.checked == 3 and report.unsealed == 0


def test_deleting_a_row_before_the_newest_is_detected(svc) -> None:
    for i in range(3):
        audit.record(svc.session, actor="system", event=f"e{i}", entity="x", entity_id=i, now=NOW)
    audit.seal(svc.session)
    middle = svc.session.query(AuditEntry).filter_by(seq=2).one()
    svc.session.delete(middle)
    svc.session.flush()
    report = audit.verify_chain(svc.session)
    assert not report.ok and report.reason == "a row is missing before this one"


# ---------------------------------------------------------------- intake commits each item


def test_a_failure_later_in_the_batch_keeps_earlier_items(svc, visits, monkeypatch) -> None:
    import claimmend.intake as intake

    outbox = svc.settings.his_inbox / "claims"
    outbox.mkdir(parents=True)
    good, bad = _listed(visits)[7], _listed(visits)[8]
    (outbox / "a.json").write_text(json.dumps(claim_bundle(good.claim)), encoding="utf-8")
    (outbox / "b.json").write_text(json.dumps(claim_bundle(bad.claim)), encoding="utf-8")
    real = intake.ingest

    def flaky(svc, item):  # noqa: ANN001, ANN202
        if item.key.endswith("b.json"):
            raise KeyError("unexpected field")  # not an IntakeError: used to abort the whole poll
        return real(svc, item)

    monkeypatch.setattr(intake, "ingest", flaky)
    result = intake.poll_his(svc)
    assert result == {"read": 2, "processed": 1, "waiting": 0, "failed": 1}
    assert (outbox / ".done" / "a.json").exists() and (outbox / "b.json").exists()


def test_fhir_cursor_stops_at_the_oldest_item_not_yet_stored(tmp_path) -> None:
    from claimmend.adapters.base import Inbound
    from claimmend.adapters.fhir_rest import FhirRestAdapter

    adapter = FhirRestAdapter("http://his.test", "", tmp_path)
    adapter._seen({"resourceType": "Claim", "id": "1", "meta": {"lastUpdated": "2026-12-01T10:00:00Z"}}, True)
    adapter._seen({"resourceType": "Claim", "id": "2", "meta": {"lastUpdated": "2026-12-01T11:00:00Z"}}, True)
    adapter.ack(Inbound(kind="claim", key="Claim/2"))
    assert adapter.next_cursor() == "2026-12-01T10:00:00Z", "claim 1 is not stored yet"
    adapter.ack(Inbound(kind="claim", key="Claim/1"))
    assert adapter.next_cursor() == "2026-12-01T11:00:00Z"
