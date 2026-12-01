"""The typed resource shapes (src/api/types.py, issue #44) match real responses.

TypedDicts are annotations only, so nothing checks them at runtime. This test
does: every field a type declares, when present in a response recorded from
OpenProject 14-17 (tests/contract/fixtures), must hold a value of the declared
type. A wrong annotation (say, percentageDone declared str) fails here.
"""

import json
import typing
from pathlib import Path

import pytest
from typing_extensions import get_type_hints, is_typeddict

from src.api import types as t

FIXTURES = Path(__file__).resolve().parent / "contract" / "fixtures"
MAJORS = sorted((d.name for d in FIXTURES.iterdir() if d.is_dir()), key=int)


def _body(major, name):
    return json.loads((FIXTURES / major / f"{name}.json").read_text())["body"]


def _bind(hint, bound):
    """``hint`` with its type variables replaced (List[T] -> List[WorkPackage])."""
    if hint in bound:
        return bound[hint]
    args = typing.get_args(hint)
    if not args:
        return hint
    return typing.get_origin(hint)[tuple(_bind(a, bound) for a in args)]


def _check(value, hint, path):
    """Assert ``value`` fits ``hint``; returns the number of fields checked."""
    origin = typing.get_origin(hint)
    args = typing.get_args(hint)
    if hint is typing.Any:
        return 1
    if origin is typing.Union:
        if value is None:
            assert type(None) in args, f"{path}: null, but declared {hint}"
            return 1
        (inner,) = [a for a in args if a is not type(None)]
        return _check(value, inner, path)
    if is_typeddict(hint) or is_typeddict(origin):
        assert isinstance(value, dict), f"{path}: expected an object, got {value!r}"
        hints = get_type_hints(origin or hint)
        if origin is not None:  # a generic like Collection[WorkPackage]: bind T
            bound = dict(zip(origin.__parameters__, args))
            hints = {k: _bind(v, bound) for k, v in hints.items()}
        return 1 + sum(
            _check(value[k], hints[k], f"{path}.{k}") for k in hints if k in value
        )
    if origin in (list, typing.List):
        assert isinstance(value, list), f"{path}: expected a list, got {value!r}"
        return 1 + sum(_check(v, args[0], f"{path}[{i}]") for i, v in enumerate(value))
    if origin in (dict, typing.Dict):
        assert isinstance(value, dict), f"{path}: expected an object, got {value!r}"
        return 1
    if hint is bool:
        assert isinstance(value, bool), f"{path}: expected bool, got {value!r}"
        return 1
    if hint is int:
        assert isinstance(value, int) and not isinstance(value, bool), (
            f"{path}: {value!r}"
        )
        return 1
    assert isinstance(value, hint), f"{path}: expected {hint.__name__}, got {value!r}"
    return 1


CASES = [
    ("work_package", t.WorkPackage),
    ("work_package_created", t.WorkPackage),
    ("percentage_done_update_work_based", t.WorkPackage),
    ("work_packages_collection", t.Collection[t.WorkPackage]),
    ("project", t.Project),
    ("projects_collection", t.Collection[t.Project]),
    ("users_me", t.User),
]


@pytest.mark.parametrize("major", MAJORS)
@pytest.mark.parametrize("name,hint", CASES, ids=[c[0] for c in CASES])
def test_recorded_responses_fit_the_declared_types(major, name, hint):
    checked = _check(_body(major, name), hint, name)
    assert checked > 5, f"only {checked} fields checked: is the fixture empty?"


def test_the_checker_catches_a_wrong_annotation():
    class Wrong(t.TypedDict, total=False):  # type: ignore[misc]
        subject: int

    with pytest.raises(AssertionError, match="subject"):
        _check(_body("17", "work_package"), Wrong, "work_package")
