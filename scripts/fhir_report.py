"""Summarise the HL7 validator's output; exit 1 if any file has an error or fatal issue.

Writes a Markdown table to $GITHUB_STEP_SUMMARY when it is set.
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path


def outcomes(data: dict) -> list[dict]:
    if data.get("resourceType") == "Bundle":
        return [e["resource"] for e in data.get("entry", [])]
    return [data]


def main() -> int:
    path, expected = Path(sys.argv[1]), int(sys.argv[2])
    if not path.exists():
        print(f"validator produced no output ({path}); see .cache/validation/validator.log")
        return 1
    files = outcomes(json.loads(path.read_text(encoding="utf-8")))
    errors: Counter[str] = Counter()
    warnings: Counter[str] = Counter()
    bad_files = 0
    for outcome in files:
        source = next(
            (e.get("valueString") for e in outcome.get("extension", []) if e.get("url", "").endswith("file")),
            "?",
        )
        file_errors = 0
        for issue in outcome.get("issue", []):
            text = issue.get("details", {}).get("text") or issue.get("diagnostics", "")
            if issue.get("severity") in {"error", "fatal"}:
                errors[text[:160]] += 1
                file_errors += 1
                print(f"ERROR {Path(str(source)).name}: {text}")
            elif issue.get("severity") == "warning":
                warnings[text[:160]] += 1
        bad_files += file_errors > 0
    lines = [
        "| Check | Value |",
        "|---|---|",
        f"| Bundles validated | {len(files)} of {expected} |",
        f"| Bundles with errors | {bad_files} |",
        f"| Distinct warnings | {len(warnings)} |",
    ]
    lines += ["", "Most common warnings:", ""] + [f"- {n} x {w}" for w, n in warnings.most_common(8)]
    report = "\n".join(lines)
    print(report)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("## NPHIES profile validation\n\n" + report + "\n")
    return 1 if bad_files or len(files) != expected else 0


if __name__ == "__main__":
    sys.exit(main())
