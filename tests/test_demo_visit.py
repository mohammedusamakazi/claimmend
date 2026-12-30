"""The recorded demo's story holds: each fresh claim leads to the step the narration describes.

Runs the three demo claims through intake, rules, the note reader (with a model that answers
correctly) and the approval path, in memory."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import select

from claimmend.ai import ModelRequest, ModelResult, ModelRouter
from claimmend.approvals import decide
from claimmend.fhir.build import claim_bundle
from claimmend.intake import ingest_claim, ingest_note
from claimmend.models import ClaimCase, Proposal, User
from evals.harness import eval_services
from simulator import demo_visit

DAY = date(2026, 11, 24)


class ReadsThePlan:
    """Quotes the treatment plan when the note states it, as a correct model would."""

    name = "reads-the-plan"

    def __init__(self, plans: list[str]) -> None:
        self.plans = plans

    def generate_json(self, request: ModelRequest, model: str) -> ModelResult:
        found = [
            {"element": "treatment-plan", "quote": plan, "value": None}
            for plan in self.plans
            if plan in request.prompt and "treatment-plan" in request.prompt
        ]
        return ModelResult(data={"elements": found[:1]}, model=model)


def _services(tmp_path: Path, plans: list[str]):  # noqa: ANN202
    when = datetime(2026, 11, 25, 5, 30, tzinfo=UTC)  # 08:30 in Riyadh, outside clinic sessions
    svc = eval_services("muk-family", tmp_path, when)
    svc.router = ModelRouter(ReadsThePlan(plans), "demo", session=svc.session, now=when)
    return svc


def _claims(svc) -> list[demo_visit.DemoClaim]:  # noqa: ANN001
    return demo_visit.demo_claims("family", "muk-family", svc.allow_list, set(), DAY)


def _pending(svc, case: ClaimCase) -> list[Proposal]:  # noqa: ANN001
    return list(
        svc.session.execute(
            select(Proposal).where(Proposal.case_id == case.id, Proposal.status == "pending")
        ).scalars()
    )


def _receive(svc, claim: demo_visit.DemoClaim) -> ClaimCase:  # noqa: ANN001
    case = ingest_claim(svc, claim_bundle(claim.visit.claim), source="his")
    ingest_note(svc, claim.encounter, claim.visit.note.text)
    assert case is not None
    return case


def _user(svc, role: str) -> User:  # noqa: ANN001
    return svc.session.execute(select(User).where(User.role == role)).scalars().first()


def test_three_distinct_claims_with_free_text_notes(tmp_path: Path) -> None:
    svc = _services(tmp_path, [])
    claims = _claims(svc)
    assert [c.kind for c in claims] == ["query", "quote", "raise"]
    assert len({c.claim for c in claims}) == 3
    assert len({c.visit.claim.patient.id for c in claims}) == 3
    for c in claims[1:]:
        assert len(c.visit.note.text.splitlines()) == 2, "one free-text paragraph after the encounter line"
    assert "\nPlan: \n" in claims[0].visit.note.text + "\n", "the template's Plan field is empty"
    for c in claims:
        assert all(i.serviced == DAY for i in c.visit.claim.items)
    query, quote, _ = claims
    assert query.plan not in query.visit.note.text
    assert quote.plan in quote.visit.note.text


def test_missing_plan_asks_the_doctor_then_adds_the_answer(tmp_path: Path) -> None:
    svc = _services(tmp_path, [])
    query = _claims(svc)[0]
    svc.router.provider.plans = [query.plan]  # type: ignore[union-attr]
    case = _receive(svc, query)
    [ask] = _pending(svc, case)
    assert ask.action_type == "send_doctor_query"
    decide(svc, ask, _user(svc, "billing"), approve=True)
    assert ask.status == "executed" and case.state == "waiting_doctor"

    (tmp_path / "state").mkdir()
    demo_visit.write(tmp_path / "outbox", tmp_path / "state", [query])
    answered = demo_visit.answer(tmp_path / "outbox", tmp_path / "state", query.encounter)
    ingest_note(svc, query.encounter, answered)
    [fix] = _pending(svc, case)
    assert fix.payload["fix"]["kind"] == "set_supporting_text" and fix.payload["fix"]["text"] == query.plan
    decide(svc, fix, _user(svc, "billing"), approve=True)
    [ready] = _pending(svc, case)
    assert ready.action_type == "mark_ready"
    decide(svc, ready, _user(svc, "billing"), approve=True)
    assert case.state == "ready"


def test_plan_in_the_note_is_quoted_onto_the_claim(tmp_path: Path) -> None:
    svc = _services(tmp_path, [])
    quote = _claims(svc)[1]
    svc.router.provider.plans = [quote.plan]  # type: ignore[union-attr]
    case = _receive(svc, quote)
    [fix] = _pending(svc, case)
    assert fix.action_type == "apply_claim_fix" and fix.payload["fix"]["text"] == quote.plan
    assert fix.approvals_needed == 1


def test_underbilled_line_needs_two_people_one_the_owner(tmp_path: Path) -> None:
    svc = _services(tmp_path, [])
    raise_ = _claims(svc)[2]
    case = _receive(svc, raise_)
    [fix] = _pending(svc, case)
    assert fix.payload["fix"]["kind"] == "recalculate_amounts"
    assert fix.value_delta == demo_visit.UNDERBILLED_BY and fix.approvals_needed == 2
    decide(svc, fix, _user(svc, "billing"), approve=True)
    assert fix.status == "pending"
    decide(svc, fix, _user(svc, "owner"), approve=True)
    assert fix.status == "executed"
    [ready] = _pending(svc, case)
    assert ready.action_type == "mark_ready"
