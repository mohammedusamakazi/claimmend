"""Write synthetic visits to disk: FHIR bundles, notes and ground-truth labels.

    python -m synth.export --out data/synth --count 300
    python -m synth.export --out data/fhir --count 60 --fhir-only

Layout: `<out>/bundles/<claim id>.json`, `<out>/notes/<encounter>.txt`, `<out>/labels.jsonl`.
Same seed, same files: CI regenerates them instead of storing them in Git.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from claimmend.fhir.build import claim_bundle
from synth.visits import Visit, generate


def write(visits: list[Visit], out: Path, fhir_only: bool = False) -> int:
    (out / "bundles").mkdir(parents=True, exist_ok=True)
    if not fhir_only:
        (out / "notes").mkdir(parents=True, exist_ok=True)
    labels: list[str] = []
    for visit in visits:
        bundle = claim_bundle(visit.claim)
        path = out / "bundles" / f"{visit.claim.id}.json"
        path.write_text(json.dumps(bundle, ensure_ascii=False, indent=1), encoding="utf-8")
        if fhir_only:
            continue
        (out / "notes" / f"{visit.note.encounter_id}.txt").write_text(visit.note.text, encoding="utf-8")
        labels.append(
            json.dumps(
                {
                    "claim": visit.claim.id,
                    "encounter": visit.note.encounter_id,
                    "clinic": visit.clinic,
                    "scenario": visit.scenario,
                    "language": visit.language,
                    "payer": visit.claim.coverage.payer_license,
                    "truth": visit.truth,
                    "tags": visit.tags,
                },
                ensure_ascii=False,
            )
        )
    if labels:
        (out / "labels.jsonl").write_text("\n".join(labels) + "\n", encoding="utf-8")
    return len(visits)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--count", type=int, default=300)
    parser.add_argument("--seed", type=int, default=11)
    parser.add_argument("--fhir-only", action="store_true", help="bundles only, for the validator")
    args = parser.parse_args()
    n = write(generate(args.count, seed=args.seed), args.out, args.fhir_only)
    print(f"wrote {n} visits to {args.out}")


if __name__ == "__main__":
    main()
