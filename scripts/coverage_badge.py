"""The coverage badge's data, as a shields.io endpoint (#198).

Reads the total from coverage.py's XML report and the floor from
pyproject.toml ([tool.coverage.report] fail_under), and prints the JSON that
https://img.shields.io/endpoint reads: red below the floor, green otherwise.
CI's *Unit tests (current era)* job runs it on main, and its *Coverage badge* job pushes the
result to the `badges` branch, which the README's badge reads.

    python scripts/coverage_badge.py coverage.xml > coverage.json
"""

import json
import sys
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

from coverage.results import display_covered, should_fail_under

ROOT = Path(__file__).resolve().parent.parent


def total(report: Path) -> float:
    """The share of lines covered, in percent, as coverage.py counts it."""
    root = ET.parse(report).getroot()
    valid = int(root.get("lines-valid", "0"))
    covered = int(root.get("lines-covered", "0"))
    return 100.0 * covered / valid if valid else 0.0


def floor(pyproject: Path = ROOT / "pyproject.toml") -> float:
    config = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    return float(config["tool"]["coverage"]["report"]["fail_under"])


def badge(percent: float, minimum: float) -> dict[str, object]:
    # coverage.py's own rounding, so the badge agrees with the terminal report
    # and with the check that fails CI (precision 0, as configured): 92.6%
    # shows as 93% and passes a floor of 93.
    return {
        "schemaVersion": 1,
        "label": "coverage",
        "message": f"{display_covered(percent, 0)}%",
        "color": "red" if should_fail_under(percent, minimum, 0) else "brightgreen",
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: coverage_badge.py COVERAGE_XML", file=sys.stderr)
        return 2
    print(json.dumps(badge(total(Path(argv[1])), floor())))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
