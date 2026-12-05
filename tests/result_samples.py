"""A sample of every result model (ADR 0002, part 6).

tests/test_result_samples.py renders each sample and validates its JSON dump
with jsonschema's Draft202012Validator against the output schema its tool
lists, and fails for a model in ``openproject_mcp/results/`` without a
sample here. Each area's migration adds the samples of its models: with
every field set, and again with what can be null or empty left so, when that
renders differently.
"""

import importlib
import pkgutil
from pathlib import Path

import openproject_mcp.results as results
from openproject_mcp.results import Notice, Page, Ref, ResultModel

SAMPLES: list[ResultModel] = [
    Ref(id=42, name="Platform"),
    Ref(id=None, name=None),  # one the API key can't see
    Page(
        offset=20, count=20, total=45, total_exact=True, next_offset=40, truncated=False
    ),
    Page(
        offset=0, count=6, total=6, total_exact=False, next_offset=None, truncated=True
    ),
    Notice(code="scan_capped", field=None, message="Only the first 2000 were checked."),
    Notice(code="deprecated", field="status", message="Use status_ids instead."),
]


def result_models() -> list[type[ResultModel]]:
    """Every result model defined in openproject_mcp/results/."""
    folder = Path(results.__file__).parent
    for module in pkgutil.iter_modules([str(folder)]):
        importlib.import_module(f"{results.__name__}.{module.name}")
    found: set[type[ResultModel]] = set()
    pending = [ResultModel]
    while pending:
        for model in pending.pop().__subclasses__():
            pending.append(model)
            if model.__module__.startswith(results.__name__ + "."):
                found.add(model)
    return sorted(found, key=lambda m: (m.__module__, m.__name__))
