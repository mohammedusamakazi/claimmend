"""A simulated clinic month, run twice: claims sent as they are, and through ClaimMend.

    python -m simulator.month --out evals/out

The same visits, defects and insurer verdicts in both arms. In the ClaimMend arm simulated people
do what the review app asks: billing staff approve proposals each afternoon, a coder approves code
changes, the owner approves learned rules on Sundays, doctors answer a query the next day (85%),
and staff fix what ClaimMend hands to them in the HIS (70%). The baseline arm sends claims as the
HIS exports them, and models no manual rework (which costs staff time in a real clinic).

All rates are assumptions for a demo, stated in ASSUMPTIONS; real numbers come from a clinic's
shadow period.
"""

from __future__ import annotations

import argparse
import json
import random
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select

from claimmend.approvals import ApprovalError, decide
from claimmend.claims import Claim, VisitNote
from claimmend.codes import load_codes
from claimmend.domain.cases import CaseEvent, CaseState
from claimmend.executor import apply_event
from claimmend.fhir.build import claim_bundle, claim_response_bundle
from claimmend.fhir.parse import parse_claim
from claimmend.intake import ingest_auth, ingest_claim, ingest_note
from claimmend.models import ClaimCase, LearnedRule, Message, Proposal, User
from claimmend.proposals import reevaluate_deferred
from claimmend.services import Services
from claimmend.triage import decide_learned, ingest_response
from evals.harness import eval_services
from evals.triage import FindsNothing
from simulator.insurer import SimulatedInsurer, insurers
from synth.defects import DEFECTS
from synth.scenarios import NOTE_LABELS
from synth.visits import Visit, generate

RIYADH = timedelta(hours=3)
ASSUMPTIONS: dict[str, Any] = {
    "visits": 220,
    "repeat_visit_share": 0.2,  # patients seen again 5 to 25 days later, billed as a consultation
    "defect_share": 0.3,  # claims the HIS exports with one documentation or billing defect
    "doctor_answers_next_day": 0.85,
    "staff_fix_handed_cases": 0.7,
    "response_days": 3,
}
# Relative frequency of each defect among defective claims (demo assumption).
DEFECT_MIX = {
    "missing_treatment-plan_in_note": 9,
    "missing_physical-examination_in_note": 7,
    "missing_history-of-present-illness_in_note": 6,
    "missing_patient-history_in_note": 5,
    "missing_vitals": 8,
    "missing_treatment-plan_not_documented": 5,
    "missing_physical-examination_not_documented": 3,
    "missing_occupation": 5,
    "no_principal_diagnosis": 4,
    "wrong_net": 3,
    "missing_quantity": 2,
    "preauth_not_referenced": 3,
    "missing_investigation": 3,
}


@dataclass
class SimVisit:
    visit: Visit  # as the HIS exports it (possibly defective)
    clean: Visit  # the same visit documented and billed correctly
    defect: str | None = None
    repeat_of: str | None = None


@dataclass
class Arm:
    name: str
    claims: int = 0
    value: Decimal = Decimal(0)
    first_pass_clean: int = 0
    first_pass_paid: Decimal = Decimal(0)
    paid_in_month: Decimal = Decimal(0)
    rejected_first_pass: Counter[str] = field(default_factory=Counter)
    rejected_value_first_pass: Decimal = Decimal(0)
    extra: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "claims": self.claims,
            "value_sar": str(self.value),
            "first_pass_accepted_claims": self.first_pass_clean,
            "first_pass_acceptance": round(self.first_pass_clean / self.claims, 4) if self.claims else 0,
            "first_pass_paid_sar": str(self.first_pass_paid),
            "rejected_first_pass_sar": str(self.rejected_value_first_pass),
            "paid_by_month_end_sar": str(self.paid_in_month),
            "first_pass_rejections_by_reason": dict(self.rejected_first_pass.most_common()),
            **self.extra,
        }


# ---------------------------------------------------------------- the month's visits


def _repeat(visit: Visit, days: int, n: int) -> Visit:
    claim = visit.claim.model_copy(deep=True)
    suffix = f"-R{n}"
    claim.id += suffix.lower()
    claim.identifier += suffix
    claim.encounter.identifier += suffix
    claim.encounter.start += timedelta(days=days)
    claim.encounter.service_event_type = "SCSE"
    claim.created += timedelta(days=days)
    claim.items = [claim.items[0]]  # the review visit: a consultation only
    claim.items[0].serviced += timedelta(days=days)
    claim.preauth_refs = []
    claim.supporting_info = [i for i in claim.supporting_info if i.category != "investigation-result"]
    claim.total = claim.expected_total()
    note = VisitNote(
        encounter_id=claim.encounter.identifier,
        text=visit.note.text.replace(visit.note.encounter_id, claim.encounter.identifier),
        language=visit.note.language,
    )
    return replace(visit, claim=claim, note=note, auth=None)


def build_month(seed: int = 31) -> tuple[list[SimVisit], list[Claim]]:
    rng = random.Random(seed)
    base = generate(ASSUMPTIONS["visits"], seed=seed)
    month: list[SimVisit] = [SimVisit(visit=v, clean=v) for v in base]
    for n, v in enumerate(base):
        if (
            v.claim.items[0].code in {"83600-00-10", "DEMO-CONS-GP"}
            and v.claim.service_date().day <= 23
            and rng.random() < ASSUMPTIONS["repeat_visit_share"]
        ):
            again = _repeat(v, rng.randint(5, 25), n)
            if again.claim.service_date().month == v.claim.service_date().month:
                month.append(SimVisit(visit=again, clean=again, repeat_of=v.claim.identifier))
    names, weights = zip(*DEFECT_MIX.items(), strict=True)
    for sim in month:
        if sim.repeat_of is None and rng.random() < ASSUMPTIONS["defect_share"]:
            for _ in range(5):  # some defects need a lab or an authorization; try another
                name = rng.choices(names, weights)[0]
                case = DEFECTS[name](sim.visit, rng)
                if case is not None:
                    sim.visit, sim.defect = case.visit, name
                    break
    # Last quarter's HbA1c for some diabetes patients: within the code list's 90 days? No, 95 to 115.
    history = []
    for sim in month:
        if any(i.code == "DEMO-LAB-HBA1C" for i in sim.clean.claim.items) and rng.random() < 0.5:
            earlier = sim.clean.claim.model_copy(deep=True)
            gap = timedelta(days=rng.randint(95, 115))
            earlier.id = earlier.identifier = sim.clean.claim.identifier + "-Q3"
            earlier.encounter.identifier += "-Q3"
            earlier.created -= gap
            for item in earlier.items:
                item.serviced -= gap
            history.append(earlier)
    month.sort(key=lambda s_: s_.visit.claim.encounter.start)
    return month, history


# ---------------------------------------------------------------- simulated people


def _at(day: date, hour: int) -> datetime:
    return datetime.combine(day, time(hour), tzinfo=UTC) - RIYADH


def _set_now(svc: Services, moment: datetime) -> None:
    svc.now = moment
    if svc.router is not None:
        svc.router.now = moment


def _user(svc: Services, role: str) -> User:
    return svc.session.execute(select(User).where(User.role == role)).scalars().first()  # type: ignore[return-value]


def staff_pass(svc: Services) -> int:
    """Billing staff work the approvals queue; the coder and owner approve what needs them."""
    reevaluate_deferred(svc)
    done = 0
    for _ in range(4):  # approvals unlock checks that propose more
        pending = list(
            svc.session.execute(
                select(Proposal).where(Proposal.status == "pending").order_by(Proposal.id)
            ).scalars()
        )
        if not pending:
            break
        for p in pending:
            people = ["billing", "owner"] if p.approvals_needed >= 2 else [p.approver_role or "billing"]
            for role in people:
                if p.status != "pending":
                    break
                try:
                    decide(svc, p, _user(svc, "billing" if role == "billing" else role), approve=True)
                    done += 1
                except ApprovalError:
                    pass
    return done


def staff_fix_in_his(svc: Services, sims: dict[str, SimVisit], rng: random.Random) -> int:
    """What ClaimMend handed to a person: staff correct it in the HIS, which exports the claim again."""
    fixed = 0
    rows = svc.session.execute(
        select(ClaimCase).where(ClaimCase.state == CaseState.WAITING_STAFF.value)
    ).scalars()
    for case in list(rows):
        has_proposal = svc.session.execute(
            select(Proposal.id).where(Proposal.case_id == case.id, Proposal.status == "pending")
        ).first()
        sim = sims.get(case.claim_identifier)
        if has_proposal or sim is None or rng.random() > ASSUMPTIONS["staff_fix_handed_cases"]:
            continue
        clean = sim.clean.claim.model_copy(deep=True)
        current = parse_claim(case.bundle)
        clean.items = [
            ci if ci.code == cur.code else cur for ci, cur in zip(clean.items, current.items, strict=False)
        ]
        clean.total = clean.expected_total()
        ingest_claim(svc, claim_bundle(clean), source="staff-fix")
        fixed += 1
    return fixed


def doctors_answer(svc: Services, sims: dict[str, SimVisit], since: datetime, rng: random.Random) -> int:
    answered = 0
    messages = svc.session.execute(
        select(Message).where(Message.direction == "out", Message.created_at >= since)
    )
    for message in list(messages.scalars()):
        case = svc.session.get(ClaimCase, message.case_id)
        if (
            case is None
            or case.state != CaseState.WAITING_DOCTOR.value
            or rng.random() > ASSUMPTIONS["doctor_answers_next_day"]
        ):
            continue
        sim = sims[case.claim_identifier]
        labels = NOTE_LABELS["ar" if sim.clean.language == "ar" else "en"]
        added = [
            f"{labels[e]}: {sim.clean.truth[e]}"
            for e in labels
            if e != "vitals"
            and sim.clean.truth.get(e)
            and normalise_in(sim.clean.truth[e], case.note_text or "") is False
        ]
        ingest_note(svc, case.encounter, (case.note_text or "") + "\n" + "\n".join(added))
        answered += 1
    return answered


def normalise_in(part: str | None, whole: str) -> bool:
    return bool(part) and " ".join((part or "").split()).lower() in " ".join(whole.split()).lower()


# ---------------------------------------------------------------- the two arms


def _record_first(arm: Arm, claim: Claim, response: Any, first: set[str]) -> None:
    if claim.identifier in first:
        return
    first.add(claim.identifier)
    if response.outcome == "approved":
        arm.first_pass_clean += 1
    arm.first_pass_paid += response.benefit()
    for item in response.items:
        if item.outcome == "rejected":
            arm.rejected_first_pass.update(item.reasons)
            arm.rejected_value_first_pass += next(
                i.net for i in claim.items if i.sequence == item.item_sequence
            )


def run_baseline(month: list[SimVisit], history: list[Claim]) -> Arm:
    codes = load_codes()
    payers = insurers(codes)
    for claim in history:
        payers[claim.coverage.payer_license].remember(claim)
    arm, first = Arm("as exported"), set[str]()
    for sim in month:
        claim = sim.visit.claim
        if claim.coverage.payer_license == "DEMO-INS-X":
            continue
        if sim.visit.auth:
            payers[claim.coverage.payer_license].authorize(sim.visit.auth)
        arm.claims += 1
        arm.value += claim.total
        response = payers[claim.coverage.payer_license].adjudicate(
            claim, claim.service_date() + timedelta(days=1)
        )
        _record_first(arm, claim, response, first)
        arm.paid_in_month += response.benefit()
    return arm


def run_claimmend(
    month: list[SimVisit],
    history: list[Claim],
    workdir: Path,
    seed: int = 7,
    services: dict[str, Services] | None = None,
    until: date | None = None,
    people_until: date | None = None,
) -> Arm:
    """`services` (one per clinic key) lets the demo seed play into a real installation; `until`
    stops the month early, and after `people_until` nobody acts, so the queues are left full."""
    rng = random.Random(seed)
    codes = load_codes()
    payers: dict[str, SimulatedInsurer] = insurers(codes)
    arm, first = Arm("with ClaimMend"), set[str]()
    start = min(s_.visit.claim.service_date() for s_ in month)
    own_services = services is None
    services = services or {
        c: eval_services(f"muk-{c}", workdir / c, _at(start, 8), FindsNothing(), "stub")
        for c in ("family", "skin")
    }
    month = [s_ for s_ in month if s_.visit.clinic in services]
    history = [h for h in history if ("family" if "FAMILY" in h.identifier else "skin") in services]
    sims = {s_.visit.claim.identifier: s_ for s_ in month}
    for claim in history:
        payers[claim.coverage.payer_license].remember(claim)
        clinic_key = "family" if "FAMILY" in claim.identifier else "skin"
        if clinic_key not in services:
            continue
        svc = services[clinic_key]
        case = ingest_claim(svc, claim_bundle(claim), source="history")
        case.state, case.paid = CaseState.CLOSED.value, claim.total
    by_day: dict[date, list[SimVisit]] = defaultdict(list)
    for sim in month:
        by_day[sim.visit.claim.service_date()].append(sim)
    due: dict[date, list[tuple[Services, Claim, Any]]] = defaultdict(list)  # responses by arrival day
    end = until or max(by_day) + timedelta(days=25)
    day = start
    stats: Counter[str] = Counter()
    while day <= end:
        people = people_until is None or day <= people_until
        for clinic, svc in services.items():
            # 09:00: the HIS has the insurer responses that arrived; ClaimMend triages them.
            _set_now(svc, _at(day, 9))
            for rsvc, claim, response in [d for d in due.get(day, []) if d[0] is svc]:
                _record_first(arm, claim, response, first)
                ingest_response(rsvc, claim_response_bundle(response, claim))
            # 10:00: doctors answer yesterday's queries by updating the note in the HIS.
            _set_now(svc, _at(day, 10))
            if people:
                stats["doctor_answers"] += doctors_answer(svc, sims, _at(day, 0) - timedelta(days=1), rng)
            # 13:00: staff work the queues, fix what was handed to them, and send ready claims.
            _set_now(svc, _at(day, 13))
            if people:
                stats["approvals"] += staff_pass(svc)
                stats["staff_his_fixes"] += staff_fix_in_his(svc, sims, rng)
                stats["approvals"] += staff_pass(svc)
                if day.weekday() == 6:  # the owner reviews learned rules on Sundays
                    for rule in list(
                        svc.session.execute(
                            select(LearnedRule).where(LearnedRule.status == "proposed")
                        ).scalars()
                    ):
                        decide_learned(svc, rule, True, "user:owner", None)
                        stats["learned_rules_approved"] += 1
                for case in list(
                    svc.session.execute(select(ClaimCase).where(ClaimCase.state == "ready")).scalars()
                ):
                    apply_event(svc, case, CaseEvent.SENT_BY_STAFF, "user:billing")
                    if case.sent_at is not None:
                        case.resubmissions += 1
                        stats["resubmissions"] += 1
                    case.sent_at = svc.now
                    claim = parse_claim(case.bundle)
                    response = payers[case.payer_license].adjudicate(claim, day)
                    due[day + timedelta(days=ASSUMPTIONS["response_days"])].append((svc, claim, response))
            # 20:00: the HIS exports the day's claims and notes; ClaimMend checks them.
            _set_now(svc, _at(day, 20))
            for sim in by_day.get(day, []):
                if sim.visit.clinic != clinic:
                    continue
                if sim.visit.auth:
                    payers[sim.visit.claim.coverage.payer_license].authorize(sim.visit.auth)
                    ingest_auth(svc, sim.visit.auth)
                case = ingest_claim(svc, claim_bundle(sim.visit.claim), source="his")
                ingest_note(svc, sim.visit.note.encounter_id, sim.visit.note.text)
                if case.state == CaseState.SKIPPED_PAYER.value:
                    stats["skipped_payer"] += 1
                else:
                    arm.claims += 1
                    arm.value += sim.visit.claim.total
        day += timedelta(days=1)
    for svc in services.values():
        for case in svc.session.execute(
            select(ClaimCase).where(ClaimCase.state != "skipped_payer")
        ).scalars():
            if not case.claim_identifier.endswith("-Q3"):
                arm.paid_in_month += case.paid or Decimal(0)
        stats["proposals"] += svc.session.query(Proposal).count()
        stats["doctor_queries"] += svc.session.query(Message).filter_by(direction="out").count()
        minutes = svc.profile.minutes_saved
        for p in svc.session.execute(select(Proposal).where(Proposal.status == "executed")).scalars():
            stats["staff_minutes_saved"] += int(minutes.get(p.action_type, 0))
        stats["learned_rules"] += (
            svc.session.query(LearnedRule).filter(LearnedRule.status == "approved").count()
        )
        if own_services:
            svc.session.close()
    arm.extra = {"activity": dict(stats)}
    return arm


def simulate(seed: int = 31) -> dict[str, Any]:
    month, history = build_month(seed)
    baseline = run_baseline(month, history)
    with tempfile.TemporaryDirectory() as tmp:
        claimmend = run_claimmend(month, history, Path(tmp))
    defects = Counter(s_.defect for s_ in month if s_.defect)
    return {
        "assumptions": ASSUMPTIONS,
        "visits": len(month),
        "repeat_visits": sum(1 for s_ in month if s_.repeat_of),
        "defective_claims": sum(defects.values()),
        "defects": dict(defects.most_common()),
        "baseline": baseline.as_dict(),
        "claimmend": claimmend.as_dict(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("evals/out"))
    parser.add_argument("--seed", type=int, default=31)
    args = parser.parse_args()
    result = simulate(args.seed)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "month.json").write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("visits", "defective_claims")}, indent=1))
    for arm in ("baseline", "claimmend"):
        r = result[arm]
        print(
            arm,
            {
                k: r[k]
                for k in (
                    "claims",
                    "first_pass_acceptance",
                    "rejected_first_pass_sar",
                    "paid_by_month_end_sar",
                )
            },
        )


if __name__ == "__main__":
    main()
