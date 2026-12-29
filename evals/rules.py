"""Rule evals: inject known defects into clean claims and measure what the rules catch.

- recall: share of defective claims where every expected rejection reason was raised;
- false alarms: share of clean claims with any blocking finding;
- per defect and per reason, so a weak rule is visible by name.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from typing import Any

from claimmend.codes import load_codes
from claimmend.config import load_profile
from claimmend.fhir.build import claim_bundle
from claimmend.fhir.parse import parse_claim
from claimmend.fixes import apply_fix
from claimmend.rules.engine import RuleContext, load_pack, run_rules
from synth.defects import Case, clean_case, inject_all
from synth.visits import Visit, generate, history_for

UNLISTED = "DEMO-INS-X"


@dataclass
class RuleReport:
    cases: int = 0
    caught: int = 0
    clean: int = 0
    false_alarms: int = 0
    by_defect: dict[str, list[int]] = field(default_factory=lambda: defaultdict(lambda: [0, 0]))
    missed: list[dict[str, Any]] = field(default_factory=list)
    alarms: Counter[str] = field(default_factory=Counter)
    with_fix: int = 0
    fixable: int = 0
    fixes_resolved: int = 0
    fixes_tried: int = 0
    unresolved: list[dict[str, Any]] = field(default_factory=list)

    @property
    def recall(self) -> float:
        return self.caught / self.cases if self.cases else 0.0

    @property
    def false_alarm_rate(self) -> float:
        return self.false_alarms / self.clean if self.clean else 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "defective_claims": self.cases,
            "caught": self.caught,
            "recall": round(self.recall, 4),
            "clean_claims": self.clean,
            "false_alarms": self.false_alarms,
            "false_alarm_rate": round(self.false_alarm_rate, 4),
            "fix_proposed_where_data_exists": f"{self.with_fix}/{self.fixable}",
            "fixes_that_clear_the_reason": f"{self.fixes_resolved}/{self.fixes_tried}",
            "unresolved_fixes": self.unresolved[:20],
            "by_defect": {k: {"caught": v[0], "cases": v[1]} for k, v in sorted(self.by_defect.items())},
            "missed": self.missed[:20],
            "false_alarm_rules": dict(self.alarms),
        }


# Defects where the data for a deterministic fix exists in the claim, code list or authorizations.
FIXABLE = {
    "no_principal_diagnosis",
    "missing_quantity",
    "preauth_not_referenced",
    "above_authorized_quantity",
    "wrong_net",
    "wrong_total",
    "consultation_in_followup_period",
}


def _hits(case: Case, history: list[Any]) -> list[Any]:
    claim = case.claim
    profile = load_profile(f"muk-{case.visit.clinic}")
    ctx = RuleContext(
        claim=claim,
        codes=load_codes(),
        overlay=profile.overlay(claim.coverage.payer_license),
        history=history + case.history,
        auths=case.auths,
        submit_date=case.submit_date or claim.created.date(),
    )
    return run_rules([load_pack(p) for p in profile.rule_packs], ctx)


def evaluate_rules(count: int = 200, per_defect: int = 12) -> RuleReport:
    visits: list[Visit] = [v for v in generate(count) if v.claim.coverage.payer_license != UNLISTED]
    history = history_for(visits)
    report = RuleReport()
    for visit in visits:
        hits = [h for h in _hits(clean_case(visit), history) if h.severity == "block"]
        report.clean += 1
        if hits:
            report.false_alarms += 1
            report.alarms.update(h.rule_id for h in hits)
    for case in inject_all(visits, per_defect=per_defect):
        hits = _hits(case, history)
        raised = {h.reason_code for h in hits}
        ok = case.expects <= raised
        report.cases += 1
        report.caught += ok
        report.by_defect[case.defect][0] += ok
        report.by_defect[case.defect][1] += 1
        if not ok:
            report.missed.append(
                {
                    "defect": case.defect,
                    "claim": case.claim.identifier,
                    "expected": sorted(case.expects),
                    "raised": sorted(raised),
                }
            )
        if case.defect in FIXABLE:
            report.fixable += 1
            report.with_fix += any(h.fix is not None and h.reason_code in case.expects for h in hits)
        for hit in hits:
            if hit.fix is None or hit.reason_code not in case.expects:
                continue
            report.fixes_tried += 1
            fixed, _ = apply_fix(claim_bundle(case.claim), hit.fix)
            after = Case(**{**case.__dict__, "visit": replace(case.visit, claim=parse_claim(fixed))})
            still = {(h.rule_id, h.item_sequence) for h in _hits(after, history)}
            if (hit.rule_id, hit.item_sequence) in still:
                report.unresolved.append({"defect": case.defect, "rule": hit.rule_id, "fix": hit.fix.kind})
            else:
                report.fixes_resolved += 1
    return report
