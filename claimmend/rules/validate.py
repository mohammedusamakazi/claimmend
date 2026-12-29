"""Validate every rule pack: JSON Schema, known checks, unique ids, official reason codes.

python -m claimmend.rules.validate [--guide .cache/nphies-fs-1.0.0/package]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from claimmend.rules.engine import PACKS_DIR, load_pack


def official_reasons(guide: Path) -> set[str]:
    data = json.loads((guide / "CodeSystem-adjudication-reason.json").read_text(encoding="utf-8"))
    return {c["code"] for c in data["concept"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guide", type=Path, help="extracted nphies-fs package, to check reason codes")
    args = parser.parse_args(argv)
    reasons = official_reasons(args.guide) if args.guide else None
    failed = False
    for path in sorted(PACKS_DIR.glob("*.yaml")):
        try:
            pack = load_pack(path.stem)
        except Exception as exc:  # noqa: BLE001  (report every broken pack, then fail)
            print(f"FAIL {path.name}: {exc}")
            failed = True
            continue
        unknown = sorted({r.maps_to for r in pack.rules} - reasons) if reasons is not None else []
        if unknown:
            print(f"FAIL {path.name}: reason codes not in the guide: {', '.join(unknown)}")
            failed = True
        else:
            print(f"ok   {path.name}: {len(pack.rules)} rules, version {pack.version}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
