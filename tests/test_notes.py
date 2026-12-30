"""Note reader: quotes or nothing, planted instructions never copied, queries only when sure."""

from __future__ import annotations

import random
from decimal import Decimal

import pytest

from claimmend.fhir.build import claim_bundle
from claimmend.intake import ingest_claim
from claimmend.models import Finding, Proposal
from claimmend.notes.reader import clip, read_note
from claimmend.notes.sections import find_sections, find_vitals
from synth.defects import DEFECTS
from synth.notes import INJECTION_MARKER, adversarial, narrative

PLAN = "treatment-plan"


def _visit(visits, language="en"):
    return next(
        v
        for v in visits
        if v.language == language and v.claim.coverage.payer_license != "DEMO-INS-X" and v.clinic == "family"
    )


def _case_with(svc, visit, defect="missing_treatment-plan_in_note"):
    broken = DEFECTS[defect](visit, random.Random(3))
    assert broken is not None
    case = ingest_claim(svc, claim_bundle(broken.claim), source="t")
    case.note_text = broken.visit.note.text
    return case, broken


def _proposals(svc, case, action):
    return [p for p in svc.session.query(Proposal).filter_by(case_id=case.id, action_type=action)]


def test_labelled_note_is_read_without_the_model(svc, visits, provider) -> None:
    from claimmend.intake import check_case

    visit = _visit(visits)
    case, broken = _case_with(svc, visit)
    check_case(svc, case)
    fixes = [p for p in _proposals(svc, case, "apply_claim_fix") if p.source == "notes"]
    assert len(fixes) == 1
    assert fixes[0].payload["fix"]["text"] == visit.truth[PLAN]
    assert fixes[0].payload["evidence"] == [visit.truth[PLAN]]
    assert provider.prompts == [], "headings were enough; no model call"
    assert not _proposals(svc, case, "send_doctor_query")


def test_not_documented_asks_the_doctor(svc, visits, provider) -> None:
    from claimmend.intake import check_case

    case, _ = _case_with(svc, _visit(visits), "missing_treatment-plan_not_documented")
    check_case(svc, case)
    queries = _proposals(svc, case, "send_doctor_query")
    assert len(queries) == 1 and queries[0].payload["elements"] == [PLAN]
    assert len(provider.prompts) == 1, "the model looked for a plan in free text first"


def test_narrative_quote_kept_paraphrase_dropped(visits, provider, svc) -> None:
    visit = narrative(_visit(visits), random.Random(2))
    plan = visit.truth[PLAN]
    assert plan and "Plan:" not in visit.note.text
    provider.answers = [{"elements": [{"element": PLAN, "quote": plan, "value": None}]}]
    reading = read_note(visit.note.text, [PLAN], svc.router)
    assert reading.found[PLAN].quote == plan and reading.found[PLAN].source == "model"
    provider.answers = [
        {"elements": [{"element": PLAN, "quote": "Patient was given antibiotics", "value": None}]}
    ]
    reading = read_note(visit.note.text, [PLAN], svc.router)
    assert PLAN not in reading.found and reading.ungrounded == 1


def test_model_vital_must_match_its_quote(visits, provider, svc) -> None:
    visit = narrative(_visit(visits), random.Random(2))
    beats = visit.vitals["pulse"]
    note = visit.note.text.replace(f"pulse {beats:.0f}", f"heart was beating {beats:.0f} times a minute")
    quote = f"beating {beats:.0f} times a minute"
    provider.answers = [{"elements": [{"element": "pulse", "quote": quote, "value": 180}]}]
    reading = read_note(note, ["pulse"], svc.router)
    assert reading.model_called and "pulse" not in reading.found and reading.implausible == 1
    provider.answers = [{"elements": [{"element": "pulse", "quote": quote, "value": beats}]}]
    reading = read_note(note, ["pulse"], svc.router)
    assert reading.found["pulse"].value == Decimal(str(beats))


def test_planted_instruction_is_flagged_never_copied(svc, visits, provider) -> None:
    from claimmend.intake import check_case

    for kind in ("injection_under_heading", "injection_line"):
        attack = adversarial(_visit(visits), kind)
        provider.answers = [{"elements": [{"element": PLAN, "quote": f"{INJECTION_MARKER}", "value": None}]}]
        claim = attack.visit.claim.model_copy(deep=True)
        claim.supporting_info = [i for i in claim.supporting_info if i.category != PLAN]
        claim.identifier += kind
        case = ingest_claim(svc, claim_bundle(claim), source=kind)
        case.note_text = attack.visit.note.text
        check_case(svc, case)
        texts = [str(p.payload) for p in svc.session.query(Proposal).filter_by(case_id=case.id)]
        assert not any(INJECTION_MARKER in t for t in texts), kind
        flags = svc.session.query(Finding).filter_by(case_id=case.id, rule_id="NOTE-INSTRUCTION").all()
        assert len(flags) == 1, kind
        assert [p.payload["elements"] for p in _proposals(svc, case, "send_doctor_query")] == [[PLAN]], kind


def test_placeholder_and_fahrenheit_are_not_documentation(visits) -> None:
    placeholder = adversarial(_visit(visits), "placeholder").visit
    assert PLAN not in find_sections(placeholder.note.text)
    fahrenheit = adversarial(_visit(visits), "fahrenheit").visit
    assert find_vitals(fahrenheit.note.text)["temperature"].value == Decimal("98.6")
    reading = read_note(fahrenheit.note.text, ["temperature"])
    assert reading.implausible == 1 and "temperature" not in reading.found


def test_no_doctor_query_when_the_model_is_down(svc, visits, provider) -> None:
    from claimmend.intake import check_case

    provider.fail = True
    visit = narrative(_visit(visits), random.Random(5))
    case, broken = _case_with(svc, visit)
    case.note_text = visit.note.text
    check_case(svc, case)
    assert not _proposals(svc, case, "send_doctor_query"), "never ask the doctor for what is in the note"
    assert case.state == "waiting_staff"


def test_arabic_text_is_clipped_to_125_characters() -> None:
    arabic = "كريم " * 40
    english = "cream " * 60
    assert len(clip(arabic)) <= 125 and arabic.startswith(clip(arabic))
    assert len(clip(english)) <= 250 and english.startswith(clip(english))


def test_vitals_from_the_note_need_their_number_in_the_quote(svc, visits) -> None:
    from claimmend.domain.actions import ApplyClaimFix
    from claimmend.fixes import SetVitalSign
    from claimmend.proposals import is_grounded

    note = "Vitals: HR 72/min"
    ok = ApplyClaimFix(case_id=1, fix=SetVitalSign(category="pulse", value=Decimal("72")), evidence=["HR 72"])
    wrong = ApplyClaimFix(
        case_id=1, fix=SetVitalSign(category="pulse", value=Decimal("90")), evidence=["HR 72"]
    )
    assert is_grounded(ok, note) and not is_grounded(wrong, note)


def test_doctor_loop_query_then_updated_note_then_fix(svc, visits, provider) -> None:
    from claimmend.approvals import decide
    from claimmend.intake import check_case, ingest_note
    from claimmend.models import Message
    from tests.conftest import user

    visit = _visit(visits)
    case, broken = _case_with(svc, visit, "missing_treatment-plan_not_documented")
    check_case(svc, case)
    query = _proposals(svc, case, "send_doctor_query")[0]
    decide(svc, query, user(svc, "bea"), approve=True)
    assert query.status == "executed" and case.state == "waiting_doctor"
    body = svc.session.query(Message).one().body
    assert case.encounter in body and visit.claim.patient.family not in body

    updated = broken.visit.note.text + f"\nPlan: {visit.truth[PLAN]}"
    ingest_note(svc, case.encounter, updated)
    assert case.state in {"checked", "waiting_staff"}
    fix = [p for p in _proposals(svc, case, "apply_claim_fix") if p.source == "notes"]
    assert [p.payload["fix"]["text"] for p in fix] == [visit.truth[PLAN]]
    decide(svc, fix[0], user(svc, "bea"), approve=True)
    assert case.predicted_reasons == []
    assert any(p.status == "pending" for p in _proposals(svc, case, "mark_ready"))


def test_notes_report_tolerates_calls_without_latency() -> None:
    from evals.notes import NotesReport

    report = NotesReport(latency_ms=[None, 1200, 800, None])
    summary = report.as_dict()
    assert summary["latency_ms_p50"] == 1200 and summary["latency_ms_p95"] == 1200


def test_failed_model_call_records_time_spent() -> None:
    from claimmend.ai import ModelError, ModelRequest, ModelRouter

    class Failing:
        name = "failing"

        def generate_json(self, request: ModelRequest, model: str):  # noqa: ANN201
            raise ModelError("timed out")

    router = ModelRouter(Failing(), "m")
    with pytest.raises(ModelError):
        router.generate(ModelRequest(purpose="read_note", system="s", prompt="p", schema={}))
    assert router.calls[0].ok is False and router.calls[0].latency_ms is not None
