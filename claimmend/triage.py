"""Rejection triage: what to do with each rejected line, and what to learn from it.

    claim response -> case approved / rejected -> playbook route per reason -> proposals
                                               -> missed by the rules? -> learned-rule proposal

The playbook (config/playbooks/<country>.yaml) maps each official rejection reason to a route.
Nothing here sends anything: fixes and write-offs wait for approval; appeals and messages are drafts
that staff edit and send from the HIS or the insurer portal. A learned rule changes checking only
after the owner approves it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field
from sqlalchemy import select

from claimmend import audit
from claimmend.claims import Claim, ClaimOutcome, ClaimResponse
from claimmend.domain.actions import DraftAppeal, Escalate, WriteOff
from claimmend.domain.cases import CaseEvent, CaseState
from claimmend.executor import apply_event
from claimmend.fhir.parse import BundleError, parse_claim, parse_claim_response
from claimmend.models import ClaimCase, LearnedRule, Proposal, Response
from claimmend.notes.reader import read_note
from claimmend.proposals import propose
from claimmend.services import Services

Route = Literal["claim", "note", "auth", "staff", "appeal", "write_off"]


class Play(BaseModel):
    route: Route
    label: str
    ask: str = ""  # who to hand a staff route to
    argue: str = ""  # what an appeal must show


class Playbook(BaseModel):
    version: int
    country: str
    reasons: dict[str, Play] = Field(default_factory=dict)

    def play(self, reason: str) -> Play | None:
        return self.reasons.get(reason)


@lru_cache
def load_playbook(path: Path) -> Playbook:
    with path.open(encoding="utf-8") as handle:
        return Playbook.model_validate(yaml.safe_load(handle))


def playbook(svc: Services) -> Playbook:
    return load_playbook(svc.settings.config_dir / "playbooks" / f"{svc.profile.country.lower()}.yaml")


class TriageError(ValueError):
    pass


# ---------------------------------------------------------------- intake of responses


def ingest_response(svc: Services, bundle: dict[str, Any]) -> ClaimCase | None:
    try:
        response = parse_claim_response(bundle)
    except BundleError as exc:
        raise TriageError(str(exc)) from exc
    case = svc.session.execute(
        select(ClaimCase).where(ClaimCase.claim_identifier == response.claim_identifier)
    ).scalar_one_or_none()
    if case is None or case.state == CaseState.SKIPPED_PAYER.value:
        return case  # not ours, or a payer we never process
    if svc.session.execute(select(Response.id).where(Response.external_id == response.id)).first():
        return case  # the same response read twice
    rejected = [i for i in response.items if i.outcome in {"rejected", "partial"}]
    # A whole-claim rejection may carry header errors and no item adjudications at all.
    rejected_whole = response.outcome in {"rejected", "partial"} or bool(response.errors)
    row = Response(
        case_id=case.id,
        external_id=response.id,
        outcome=response.outcome,
        reason_codes=response.reason_codes(),
        benefit=response.benefit(),
        bundle=bundle,
        received_at=svc.now,
    )
    svc.session.add(row)
    case.paid = response.benefit()
    overlay = svc.profile.overlay(case.payer_license)
    audit.record(
        svc.session,
        actor="system",
        event="response_received",
        entity="case",
        entity_id=case.id,
        data={
            "outcome": response.outcome,
            "reasons": response.reason_codes(),
            "benefit": str(response.benefit()),
        },
        now=svc.now,
    )
    if case.state != CaseState.SENT.value:
        apply_event(svc, case, CaseEvent.SENT_OUTSIDE, "system")  # sent from the HIS without telling us
    if response.outcome == "pended":
        return case  # not decided yet: the case stays sent until the final response
    if not rejected and not rejected_whole:
        apply_event(svc, case, CaseEvent.RESPONSE_APPROVED, "system")
        return case
    apply_event(svc, case, CaseEvent.RESPONSE_REJECTED, "system")
    case.deadline_at = response.created + timedelta(days=overlay.resubmission_days)
    row.triage = triage(svc, case, response)
    return case


# ---------------------------------------------------------------- triage


def triage(svc: Services, case: ClaimCase, response: ClaimResponse) -> dict[str, Any]:
    book = playbook(svc)
    claim = parse_claim(case.bundle)
    plan: list[dict[str, Any]] = []
    routes: set[str] = set()
    outcomes = list(response.items)
    if not any(o.outcome in {"rejected", "partial"} for o in outcomes):
        # Rejected as a whole: route the header errors (or "unknown") as one step for the claim.
        outcomes = [ClaimOutcome(item_sequence=0, outcome="rejected", reasons=response.errors)]
    for outcome in outcomes:
        if outcome.outcome not in {"rejected", "partial"}:
            continue
        for reason in outcome.reasons or ["unknown"]:
            play = book.play(reason)
            route = play.route if play else "staff"
            routes.add(route)
            plan.append(
                {
                    "item": outcome.item_sequence,
                    "reason": reason,
                    "route": route,
                    "label": play.label if play else "not in the playbook",
                    "predicted": reason in (case.predicted_reasons or []),
                }
            )
    apply_event(svc, case, CaseEvent.TRIAGED, "system")
    before = svc.session.execute(select(Proposal.id).order_by(Proposal.id.desc()).limit(1)).scalar() or 0

    by_route: dict[str, list[dict[str, Any]]] = {}
    for step in plan:
        by_route.setdefault(step["route"], []).append(step)
    for route_name, steps in by_route.items():
        HANDLERS[route_name](svc, case, claim, steps, book)

    learned = [
        learn(svc, case, claim, step["reason"], step["item"]) for step in plan if not step["predicted"]
    ]
    # A fix proposed before sending and never decided counts too: it is the fix for this rejection.
    acted = svc.session.execute(
        select(Proposal.id).where(
            Proposal.case_id == case.id,
            Proposal.action_type.in_(["apply_claim_fix", "draft_appeal", "send_doctor_query"]),
            (Proposal.id > before) | (Proposal.status == "pending"),
        )
    ).first()
    if acted:
        apply_event(svc, case, CaseEvent.FIX_DRAFTED, "system")
    audit.record(
        svc.session,
        actor="system",
        event="triaged",
        entity="case",
        entity_id=case.id,
        data={"plan": plan, "learned": [x for x in learned if x]},
        now=svc.now,
    )
    return {"plan": plan, "routes": sorted(routes), "learned": [x for x in learned if x]}


def _rerun(svc: Services, case: ClaimCase, claim: Claim, steps: list[dict[str, Any]], book: Playbook) -> None:
    """Claim and note routes: the rules and the note reader propose what they can."""
    from claimmend.intake import check_case

    check_case(svc, case)
    reasons = {f.reason_code for f in case.findings if f.status == "open"}
    unexplained = [s_ for s_ in steps if s_["reason"] not in reasons]
    if unexplained:
        _escalate(svc, case, unexplained, "the rules find nothing to fix for")


def _escalate(svc: Services, case: ClaimCase, steps: list[dict[str, Any]], why: str = "") -> None:
    text = "; ".join(
        f"line {s_['item']}: {s_['reason']} {s_['label']}" + (f" (ask {s_['ask']})" if s_.get("ask") else "")
        for s_ in steps
    )
    propose(
        svc,
        Escalate(case_id=case.id, reason=f"{why} {text}".strip()),
        key=f"triage-escalate:{case.id}:{text}",
        source="triage",
        rationale="needs a person",
    )


def _staff(svc: Services, case: ClaimCase, claim: Claim, steps: list[dict[str, Any]], book: Playbook) -> None:
    for step in steps:
        play = book.play(step["reason"])
        step["ask"] = play.ask if play else ""
    _escalate(svc, case, steps)


def _auth(svc: Services, case: ClaimCase, claim: Claim, steps: list[dict[str, Any]], book: Playbook) -> None:
    from claimmend.intake import check_case

    check_case(svc, case)  # an authorization that exists is proposed as a reference by the rules
    referenced = svc.session.execute(
        select(Proposal.id).where(
            Proposal.case_id == case.id,
            Proposal.action_type == "apply_claim_fix",
            Proposal.status == "pending",
        )
    ).first()
    if not referenced:
        _escalate(svc, case, steps, "authorization needed from the insurer:")


def _write_off(
    svc: Services, case: ClaimCase, claim: Claim, steps: list[dict[str, Any]], book: Playbook
) -> None:
    text = "; ".join(f"line {s_['item']}: {s_['reason']} {s_['label']}" for s_ in steps)
    propose(
        svc,
        WriteOff(case_id=case.id, reason=text),
        key=f"writeoff:{case.id}:{text}",
        source="triage",
        rationale="Nothing on the claim can change this outcome; approve to close, or reject to appeal.",
    )


def _appeal(
    svc: Services, case: ClaimCase, claim: Claim, steps: list[dict[str, Any]], book: Playbook
) -> None:
    elements = ["physical-examination", "history-of-present-illness", "treatment-plan"]
    reading = read_note(case.note_text or "", elements, svc.router, svc.profile.note_headings or None)
    quotes = [reading.found[e].quote for e in elements if e in reading.found]
    names = {
        "physical-examination": "Examination",
        "history-of-present-illness": "History",
        "treatment-plan": "Plan",
    }
    for step in steps:
        play = book.play(step["reason"])
        item = next((i for i in claim.items if i.sequence == step["item"]), None)
        if step["item"] == 0:
            line = "the whole claim"
        else:
            line = f"line {step['item']}" + (f", {item.code} {item.display}" if item else "")
        body = [
            f"Re: claim {case.claim_identifier}, encounter {case.encounter}, {line}.",
            f"{'The claim' if step['item'] == 0 else 'The line'} was rejected with {step['reason']} "
            f"({step['label']}). We ask you to reconsider it.",
        ]
        if play and play.argue:
            body.append(f"The visit note shows {play.argue}:")
        body += [f'- {names[e]}: "{reading.found[e].quote}"' for e in elements if e in reading.found]
        if not quotes:
            body.append("[The note does not record the findings; ask the doctor before sending this appeal.]")
        body.append("The visit note is attached. Please re-adjudicate the line.")
        propose(
            svc,
            DraftAppeal(
                case_id=case.id, text="\n".join(body), reason_codes=[step["reason"]], evidence=quotes
            ),
            key=f"appeal:{case.id}:{step['item']}:{step['reason']}",
            source="triage",
            rationale=f"{step['reason']}: the claim was right; appeal with the note.",
        )


HANDLERS: dict[str, Callable[[Services, ClaimCase, Claim, list[dict[str, Any]], Playbook], None]] = {
    "claim": _rerun,
    "note": _rerun,
    "auth": _auth,
    "staff": _staff,
    "appeal": _appeal,
    "write_off": _write_off,
}


# ---------------------------------------------------------------- learning from missed rejections

MIN_EVIDENCE = 2  # cases before a learned rule is proposed


def _upsert(
    svc: Services,
    payer: str,
    rule_id: str,
    merge: Callable[[dict[str, Any]], dict[str, Any]],
    case_id: int,
    why: str,
) -> str:
    row = svc.session.execute(
        select(LearnedRule).where(LearnedRule.payer_license == payer, LearnedRule.rule_id == rule_id)
    ).scalar_one_or_none()
    if row is None:
        row = LearnedRule(
            payer_license=payer,
            rule_id=rule_id,
            definition={"params": {}},
            evidence_cases=[],
            status="collecting",
            created_at=svc.now,
        )
        svc.session.add(row)
    if case_id in row.evidence_cases:
        return row.status
    params = merge(dict(row.definition.get("params", {})))
    if row.status in {"approved", "rejected"} and params != row.definition.get("params"):
        # New evidence goes beyond what was decided: propose the wider version to the owner. The
        # approved version (approved_definition) keeps applying meanwhile.
        row.status, row.version = "proposed", row.version + 1
    row.definition = {"params": params, "why": why}
    row.evidence_cases = [*row.evidence_cases, case_id]
    if row.status == "collecting" and len(row.evidence_cases) >= MIN_EVIDENCE:
        row.status = "proposed"
        audit.record(
            svc.session,
            actor="system",
            event="learned_rule_proposed",
            entity="learned_rule",
            entity_id=f"{payer}:{rule_id}",
            data={"params": params, "cases": row.evidence_cases},
            now=svc.now,
        )
    svc.session.flush()
    return row.status


def learn(
    svc: Services, case: ClaimCase, claim: Claim, reason: str, item_sequence: int
) -> dict[str, Any] | None:
    """A rejection the rules did not predict. Where a contract parameter explains it, collect evidence."""
    from claimmend.intake import _history

    item = next((i for i in claim.items if i.sequence == item_sequence), None)
    if item is None:
        return None
    payer = case.payer_license
    if reason == "CV-1-9":
        consults = {c.code for c in svc.codes.services if c.kind in {"consultation", "followup"}}
        gaps = [
            (item.serviced - p.serviced).days
            for p in _history(svc, case)
            if p.code in consults
            and p.specialty == claim.practitioner.specialty
            and p.serviced < item.serviced
        ]
        if not gaps:
            return None
        gap = min(gaps)

        def days(params: dict[str, Any]) -> dict[str, Any]:
            return {**params, "days": max(int(params.get("days", 0)), gap)}

        status = _upsert(
            svc,
            payer,
            "SA-FOLLOWUP",
            days,
            case.id,
            f"{payer} treats a consultation {gap} days after the last one as a follow-up",
        )
        return {"rule": "SA-FOLLOWUP", "payer": payer, "days": gap, "status": status}
    if reason == "BE-1-4":

        def codes(params: dict[str, Any]) -> dict[str, Any]:
            return {**params, "extra_codes": sorted({*params.get("extra_codes", []), item.code})}

        status = _upsert(
            svc, payer, "SA-PREAUTH", codes, case.id, f"{payer} requires prior authorization for {item.code}"
        )
        return {"rule": "SA-PREAUTH", "payer": payer, "code": item.code, "status": status}
    if reason == "CV-3-2":
        earlier = sorted(
            (item.serviced - p.serviced).days
            for p in _history(svc, case)
            if p.code == item.code and p.serviced < item.serviced
        )
        if not earlier:
            return None
        window = earlier[0] + 1

        def limits(params: dict[str, Any]) -> dict[str, Any]:
            current = dict(params.get("limits", {}))
            old = current.get(item.code, [1, 0])
            current[item.code] = [1, max(int(old[1]), window)]
            return {**params, "limits": current}

        status = _upsert(
            svc,
            payer,
            "SA-FREQUENCY",
            limits,
            case.id,
            f"{payer} allows {item.code} once per more than {earlier[0]} days",
        )
        return {"rule": "SA-FREQUENCY", "payer": payer, "code": item.code, "window": window, "status": status}
    return None


def decide_learned(
    svc: Services, rule: LearnedRule, approve: bool, actor: str, decided_by: int | None
) -> None:
    if rule.status != "proposed":
        raise TriageError(f"learned rule is {rule.status}, not proposed")
    if approve:
        rule.status, rule.approved_definition = "approved", dict(rule.definition)
    else:
        # Rejecting a wider version keeps the earlier approved one; rejecting the first one ends it
        # until new evidence widens it again.
        rule.status = "approved" if rule.approved_definition else "rejected"
    rule.decided_by = decided_by
    audit.record(
        svc.session,
        actor=actor,
        event="learned_rule_decided",
        entity="learned_rule",
        entity_id=f"{rule.payer_license}:{rule.rule_id}",
        data={"approve": approve, "params": rule.definition.get("params"), "version": rule.version},
        now=svc.now,
    )
