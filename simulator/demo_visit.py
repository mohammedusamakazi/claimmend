"""Fresh work for a recorded demo: the simulated HIS exports three new claims with doctor notes.

    python -m simulator.demo_visit clock 08:20     # set the demo clock to that time today (Riyadh)
    python -m simulator.demo_visit new             # write three claims and notes to the HIS outbox
    python -m simulator.demo_visit answer E9001    # the doctor adds the missing plan to the note

Demo mode only. The claims are yesterday's visits at this installation's clinic, for patients with
no earlier claim (so no follow-up rule fires), on a payer from the allow-list, and clean except for
one problem each:

- `query`: the HIS note template has an empty Plan field, so ClaimMend must ask the doctor. Code
  reads an empty heading as "not documented"; the model is not asked to guess.
- `quote`: the plan is in a free-text note (no headings, so only the local model can read it) but
  not on the claim; ClaimMend proposes adding it, quoting the doctor's words.
- `raise`: one line is billed SAR 50 below its price; fixing it raises the claim, so two people
  must approve, one of them the owner. Free-text note.
"""

from __future__ import annotations

import argparse
import json
import random
import tempfile
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from claimmend import runtime
from claimmend.config import get_settings
from claimmend.db import session_scope
from claimmend.fhir.build import claim_bundle
from claimmend.models import ClaimCase
from claimmend.payers import PayerAllowList
from evals.harness import eval_services
from synth.defects import DEFECTS
from synth.notes import narrative
from synth.scenarios import NOTE_LABELS, SCENARIOS
from synth.visits import RIYADH, Visit, make_visit
from synth.world import build_clinics

UNDERBILLED_BY = Decimal("50.00")
FIRST_NUMBER = 9001
KINDS = ("query", "quote", "raise")


@dataclass(frozen=True)
class DemoClaim:
    kind: str
    claim: str
    encounter: str
    plan: str  # the plan sentence the doctor adds when asked (query), or the one in the note (quote)
    visit: Visit


def _clean_visits(
    clinic_key: str, profile: str, allow_list: PayerAllowList, used: set[str], day: date
) -> list[Visit]:
    """English visits on `day` that pass every rule as they are, one per unused patient."""
    from claimmend.codes import load_codes
    from claimmend.intake import ingest_claim
    from claimmend.models import Finding

    codes = load_codes()
    clinic = next(c for c in build_clinics() if c.key == clinic_key)
    scenarios = [sc for sc in SCENARIOS if sc.specialty == clinic.specialty and not sc.extras]
    rng = random.Random(29)
    when = datetime.combine(day, time(10, 30), RIYADH)
    found: list[Visit] = []
    for index, (patient, coverage) in enumerate(clinic.patients):
        if patient.id in used or allow_list.find(coverage.payer_license) is None:
            continue
        sc = scenarios[len(found) % len(scenarios)]
        visit = make_visit(rng, clinic, sc, FIRST_NUMBER + len(found), when, index, codes, "en")
        if visit.auth is not None or not visit.truth.get("treatment-plan"):
            continue
        svc = eval_services(profile, Path(tempfile.mkdtemp()), when.astimezone(UTC))
        ingest_claim(svc, claim_bundle(visit.claim), source="demo-check")
        if svc.session.execute(select(Finding.id).where(Finding.status == "open")).first() is None:
            found.append(visit)
            used.add(patient.id)
        if len(found) == len(KINDS):
            return found
    raise SystemExit("not enough clean demo visits; seed a fresh demo installation")


def demo_claims(
    clinic_key: str, profile: str, allow_list: PayerAllowList, used: set[str], day: date
) -> list[DemoClaim]:
    rng = random.Random(7)
    out: list[DemoClaim] = []
    for kind, visit in zip(KINDS, _clean_visits(clinic_key, profile, allow_list, used, day), strict=True):
        plan = visit.truth["treatment-plan"] or ""
        if kind == "query":
            visit = DEFECTS["missing_treatment-plan_not_documented"](visit, rng).visit  # type: ignore[union-attr]
        elif kind == "quote":
            visit = DEFECTS["missing_treatment-plan_in_note"](visit, rng).visit  # type: ignore[union-attr]
        else:
            claim = visit.claim.model_copy(deep=True)
            claim.items[0].net -= UNDERBILLED_BY
            claim.total = claim.expected_total()
            visit = replace(visit, claim=claim)
        if kind != "query":
            visit = narrative(visit, random.Random(len(out)))
        out.append(DemoClaim(kind, visit.claim.identifier, visit.note.encounter_id, plan, visit))
    return out


def write(outbox: Path, state_dir: Path, claims: list[DemoClaim]) -> list[dict[str, str]]:
    (outbox / "claims").mkdir(parents=True, exist_ok=True)
    (outbox / "notes").mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for c in claims:
        (outbox / "claims" / f"{c.claim}.json").write_text(
            json.dumps(claim_bundle(c.visit.claim)), encoding="utf-8"
        )
        (outbox / "notes" / f"{c.encounter}.txt").write_text(c.visit.note.text, encoding="utf-8")
        row = {"kind": c.kind, "claim": c.claim, "encounter": c.encounter, "plan": c.plan}
        (state_dir / f"{c.encounter}.json").write_text(
            json.dumps({**row, "note": c.visit.note.text}), encoding="utf-8"
        )
        written.append(row)
    return written


def answer(outbox: Path, state_dir: Path, encounter: str) -> str:
    """The doctor adds the plan to the note in the HIS, which exports the note again."""
    state = json.loads((state_dir / f"{encounter}.json").read_text(encoding="utf-8"))
    label = f"{NOTE_LABELS['en']['treatment-plan']}:"
    lines = state["note"].splitlines()
    empty = [i for i, line in enumerate(lines) if line.strip() == label]
    if empty:  # fill the empty field of the note template
        lines[empty[0]] = f"{label} {state['plan']}"
    else:
        lines.append(f"{label} {state['plan']}")
    text = "\n".join(lines)
    (outbox / "notes").mkdir(parents=True, exist_ok=True)
    (outbox / "notes" / f"{encounter}.txt").write_text(text, encoding="utf-8")
    return text


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("clock").add_argument("at", help="HH:MM in Riyadh, today on the demo clock")
    sub.add_parser("new")
    sub.add_parser("answer").add_argument("encounter")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.demo_mode:
        raise SystemExit("demo mode only")
    state_dir = Path(settings.data_dir) / "demo"
    with session_scope() as session:
        current = runtime.now(session)
        if args.command == "clock":
            hour, minute = (int(x) for x in args.at.split(":"))
            local_day = (current + timedelta(hours=3)).date()
            target = datetime.combine(local_day, time(hour, minute), RIYADH).astimezone(UTC)
            runtime.advance_clock(session, (target - current).total_seconds(), "system:demo")
            print(json.dumps({"now": target.isoformat()}))
        elif args.command == "new":
            from claimmend.services import build_services

            svc = build_services(session)
            used = set(session.execute(select(ClaimCase.patient_ref)).scalars())
            yesterday = (current + timedelta(hours=3)).date() - timedelta(days=1)
            clinic_key = settings.profile.removeprefix("muk-")
            claims = demo_claims(clinic_key, settings.profile, svc.allow_list, used, yesterday)
            print(json.dumps(write(settings.his_inbox, state_dir, claims)))
        else:
            answer(settings.his_inbox, state_dir, args.encounter)
            print(json.dumps({"answered": args.encounter}))


if __name__ == "__main__":
    main()
