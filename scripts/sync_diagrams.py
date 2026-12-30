"""Copy each Mermaid source in docs/diagrams into the Markdown files that show it.

A diagram is placed between `<!-- diagram: NAME -->` and `<!-- /diagram -->`, where NAME is a file
in docs/diagrams without `.mmd`. GitHub renders the fenced Mermaid; the source stays the one place
to edit.

    python scripts/sync_diagrams.py          # rewrite the copies
    python scripts/sync_diagrams.py --check  # exit 1 if any copy differs (CI)
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIAGRAMS = ROOT / "docs" / "diagrams"
FILES = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
BLOCK = re.compile(r"(<!-- diagram: ([\w-]+) -->\n)(.*?)(<!-- /diagram -->)", re.DOTALL)


def render(text: str) -> str:
    def fill(match: re.Match[str]) -> str:
        source = DIAGRAMS / f"{match.group(2)}.mmd"
        if not source.exists():
            raise SystemExit(f"unknown diagram {match.group(2)!r}")
        body = source.read_text(encoding="utf-8").rstrip()
        return f"{match.group(1)}```mermaid\n{body}\n```\n{match.group(4)}"

    return BLOCK.sub(fill, text)


def main() -> int:
    check = "--check" in sys.argv
    stale = []
    for path in FILES:
        before = path.read_text(encoding="utf-8")
        after = render(before)
        if after != before:
            stale.append(path.relative_to(ROOT))
            if not check:
                path.write_text(after, encoding="utf-8")
    if check and stale:
        print("diagrams out of date in:", ", ".join(map(str, stale)), "- run scripts/sync_diagrams.py")
        return 1
    print("updated: " + ", ".join(map(str, stale)) if stale else "diagrams up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
