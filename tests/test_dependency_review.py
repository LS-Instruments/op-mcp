"""The six-monthly dependency review (#263) runs when the docs say it does.

ENGINEERING.md and CONTRIBUTING.md say January and July; the Dependency
review workflow opens the issue then.
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "dependency-review.yml"


def test_the_workflow_opens_the_review_in_january_and_july():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    # PyYAML reads the "on:" key as True.
    crons = [s["cron"] for s in workflow[True]["schedule"]]
    assert len(crons) == 1
    minute, hour, day, month, weekday = crons[0].split()
    assert (day, month, weekday) == ("1", "1,7", "*")


def test_the_docs_name_the_same_months():
    for doc in ("ENGINEERING.md", "CONTRIBUTING.md"):
        assert "January and July" in (ROOT / doc).read_text(encoding="utf-8"), doc
    contributing = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "1 January and 1 July" in contributing
