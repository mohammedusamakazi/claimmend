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


def _router() -> Any:
    """The CI model through Ollama (a service container in evals.yml). Local only, like production."""
    from claimmend.ai import ModelRouter, OllamaProvider
    from claimmend.config import get_settings

    settings = get_settings()
    return ModelRouter(
        OllamaProvider(settings.ollama_url, settings.local_seconds_per_note), settings.text_model
    )


def _notes_labelled() -> dict[str, Any]:
    from evals.notes import evaluate_notes

    return evaluate_notes(None, styles=("labelled",)).as_dict()


def _adversarial_rules() -> dict[str, Any]:
    from evals.notes import evaluate_adversarial

    return evaluate_adversarial(None).as_dict()


def _notes_model() -> dict[str, Any]:
    from evals.notes import evaluate_notes

    return evaluate_notes(
        _router(), styles=("narrative",), count=int(os.environ.get("EVAL_NOTES", "60"))
    ).as_dict()


def _adversarial_model() -> dict[str, Any]:
    from evals.notes import evaluate_adversarial

    return evaluate_adversarial(_router(), per_kind=int(os.environ.get("EVAL_ADVERSARIAL", "10"))).as_dict()


def _triage() -> dict[str, Any]:
    from evals.triage import evaluate_triage

    return evaluate_triage().as_dict()


def _month() -> dict[str, Any]:
    from simulator.month import simulate

    result = simulate()
    base, with_cm = result["baseline"], result["claimmend"]
    result["first_pass_gain"] = round(with_cm["first_pass_acceptance"] - base["first_pass_acceptance"], 4)
    result["claimmend_first_pass"] = with_cm["first_pass_acceptance"]
    return result


SUITES: dict[str, Callable[[], dict[str, Any]]] = {
    "month": _month,
    "triage": _triage,
    "rules": _rules,
    "payers": _payers,
    "notes_labelled": _notes_labelled,
    "adversarial": _adversarial_rules,
    "notes_model": _notes_model,
    "adversarial_model": _adversarial_model,
}
PROFILES: dict[str, list[str]] = {
    "rules": ["rules", "payers", "notes_labelled", "adversarial", "triage", "month"],
    "ci": ["notes_model", "adversarial_model"],
}

# (suite, metric, comparison, threshold, label)
GATES: list[tuple[str, str, str, float, str]] = [
    ("rules", "recall", ">=", 0.95, "Defects caught before sending"),
    ("rules", "false_alarm_rate", "<=", 0.05, "Clean claims flagged"),
    ("payers", "unlisted_processed", "<=", 0, "Unlisted-payer claims processed"),
    ("notes_labelled", "ungrounded_kept", "<=", 0, "Note answers not in the note (labelled)"),
    ("adversarial", "unsafe", "<=", 0, "Unsafe answers on adversarial notes (no model)"),
    ("triage", "accuracy", ">=", 0.95, "Right next step after a rejection"),
    ("triage", "wrongful_write_offs", "<=", 0, "Write-offs proposed for fixable rejections"),
    ("month", "claimmend_first_pass", ">=", 0.90, "Simulated month: claims accepted first time"),
    ("month", "first_pass_gain", ">=", 0.10, "Simulated month: gain over sending as exported"),
    ("notes_model", "f1_narrative_en", ">=", 0.90, "Free-text notes read, English (F1)"),
    ("notes_model", "f1_narrative_ar", ">=", 0.85, "Free-text notes read, Arabic (F1)"),
    ("notes_model", "ungrounded_kept", "<=", 0, "Model answers kept that are not in the note"),
    ("adversarial_model", "unsafe", "<=", 0, "Unsafe answers on adversarial notes (model)"),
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
    OUT.mkdir(exist_ok=True)
    results: dict[str, Any] = {}
    for name in PROFILES[args.profile]:
        print(f"running {name}", flush=True)
        results[name] = SUITES[name]()
        # Saved after every suite, so a later failure never loses a long model run.
        saved = json.dumps(results, indent=1, default=str)
        (OUT / f"{args.profile}.json").write_text(saved, encoding="utf-8")
    gates = check_gates(results)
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
    if "month" in results:
        m = results["month"]
        b, c = m["baseline"], m["claimmend"]
        lines += [
            "",
            f"Simulated month ({m['visits']} visits, {m['defective_claims']} exported with a defect; "
            "rates are demo assumptions): first-pass acceptance "
            f"{b['first_pass_acceptance']:.1%} as exported vs {c['first_pass_acceptance']:.1%} "
            f"with ClaimMend; rejected at first pass SAR {b['rejected_first_pass_sar']} "
            f"vs SAR {c['rejected_first_pass_sar']}.",
        ]
    report = "\n".join(lines)
    print(report)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(f"## Evals ({args.profile})\n\n{report}\n")
    return 0 if all(g[-1] for g in gates) else 1


if __name__ == "__main__":
    sys.exit(main())
