"""Run eval suites and enforce release gates. Writes evals/out/<profile>.json and a summary table.

python -m evals.run --profile rules     # model-free: rules, payer allow-list
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parent / "out"


def _rules() -> dict[str, Any]:
    from evals.rules import evaluate_rules

    return evaluate_rules().as_dict()


def _payers() -> dict[str, Any]:
    from evals.payers import evaluate_payers

    return evaluate_payers().as_dict()


SUITES: dict[str, Callable[[], dict[str, Any]]] = {"rules": _rules, "payers": _payers}
PROFILES: dict[str, list[str]] = {"rules": ["rules", "payers"]}

# (suite, metric, comparison, threshold, label)
GATES: list[tuple[str, str, str, float, str]] = [
    ("rules", "recall", ">=", 0.95, "Defects caught before sending"),
    ("rules", "false_alarm_rate", "<=", 0.05, "Clean claims flagged"),
    ("payers", "unlisted_processed", "<=", 0, "Unlisted-payer claims processed"),
]


def _ratio(value: Any) -> float:
    if isinstance(value, str) and "/" in value:
        done, total = value.split("/")
        return int(done) / int(total) if int(total) else 1.0
    return float(value)


def check_gates(results: dict[str, dict[str, Any]]) -> list[tuple[str, float, str, float, bool]]:
    rows = []
    for suite, metric, op, threshold, label in GATES:
        if suite not in results:
            continue
        value = _ratio(results[suite][metric])
        ok = value >= threshold if op == ">=" else value <= threshold
        rows.append((label, value, op, threshold, ok))
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=sorted(PROFILES), default="rules")
    args = parser.parse_args(argv)
    results = {name: SUITES[name]() for name in PROFILES[args.profile]}
    gates = check_gates(results)
    OUT.mkdir(exist_ok=True)
    (OUT / f"{args.profile}.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    lines = ["| Gate | Result | Threshold | Pass |", "|---|---|---|---|"]
    for label, value, op, threshold, ok in gates:
        lines.append(f"| {label} | {value:.3g} | {op} {threshold:g} | {'yes' if ok else 'NO'} |")
    if "rules" in results:
        r = results["rules"]
        lines += [
            "",
            f"{r['defective_claims']} defective and {r['clean_claims']} clean synthetic claims; "
            f"fix proposed where the data exists: {r['fix_proposed_where_data_exists']}; "
            f"fixes that clear the reason on re-check: {r['fixes_that_clear_the_reason']}.",
        ]
    report = "\n".join(lines)
    print(report)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(f"## Evals ({args.profile})\n\n{report}\n")
    return 0 if all(g[-1] for g in gates) else 1


if __name__ == "__main__":
    sys.exit(main())
