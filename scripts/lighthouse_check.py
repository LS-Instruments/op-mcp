"""Check a Lighthouse report against the landing page's thresholds (#346).

The Pages workflow (.github/workflows/pages.yml, job lighthouse) runs the
pinned Lighthouse (.github/lighthouse/) against the built page and passes the
JSON reports here: one with every category, and one with accessibility in
the dark colour scheme. It prints the scores as Markdown tables, for the job
summary, and fails when a category is below its threshold or missing.

    uv run python scripts/lighthouse_check.py report.report.json [dark.report.json]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

# The lowest score accepted per category, on Lighthouse's 0-100 scale.
THRESHOLDS = {
    "performance": 90,
    "accessibility": 95,
    "best-practices": 95,
    "seo": 100,
}


def scores(report: dict[str, Any]) -> dict[str, int | None]:
    """The score, 0-100, of each category the run was asked for (all of
    THRESHOLDS unless it ran with --only-categories), or None when Lighthouse
    gave none (a category that failed to run)."""
    categories = report.get("categories", {})
    asked = report.get("configSettings", {}).get("onlyCategories") or THRESHOLDS
    unknown = sorted(set(asked) - set(THRESHOLDS))
    if unknown:
        raise ValueError(f"no threshold for {unknown}")
    found: dict[str, int | None] = {}
    for name in THRESHOLDS:
        if name not in asked:
            continue
        score = categories.get(name, {}).get("score")
        found[name] = None if score is None else round(score * 100)
    return found


def failures(found: dict[str, int | None]) -> list[str]:
    return [
        f"{name}: {score if score is not None else 'no score'} < {THRESHOLDS[name]}"
        for name, score in found.items()
        if score is None or score < THRESHOLDS[name]
    ]


def table(found: dict[str, int | None], title: str) -> str:
    rows = [
        f"### Lighthouse: {title}",
        "",
        "| Category | Score | Threshold |",
        "|---|---|---|",
    ]
    for name, score in found.items():
        mark = "" if score is not None and score >= THRESHOLDS[name] else " ❌"
        shown = "none" if score is None else str(score)
        rows.append(f"| {name} | {shown}{mark} | {THRESHOLDS[name]} |")
    return "\n".join(rows) + "\n"


def main(argv: list[str] | None = None) -> int:
    paths = sys.argv[1:] if argv is None else argv
    if not paths:
        print(
            "usage: lighthouse_check.py REPORT.json [REPORT.json ...]", file=sys.stderr
        )
        return 2
    failed = []
    for path in paths:
        report = json.loads(Path(path).read_text(encoding="utf-8"))
        found = scores(report)
        title = f"{report.get('finalDisplayedUrl', '?')} ({Path(path).name})"
        print(table(found, title))
        failed += [f"{Path(path).name}: {failure}" for failure in failures(found)]
    for failure in failed:
        print(f"::error::Lighthouse {failure}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
