"""Output and input schemas against the last release (#321, #458; ADR 0002,
D2 (a) and part 6).

Compares each tool's output schema and input schema in the tools/list
snapshot (tests/snapshots/tools_list.json) with the ones in the last
release, and fails when a breaking change is not marked as one. Standard
library only; run from anywhere in the repository:

    uv run python scripts/schema_compat.py [--against REF] [--base REF]
                                           [--commits RANGE] [--allow-breaking]

Output schemas (ADR 0002, D2 (a); docs/versioning.md): a change is not
breaking when every result valid under the new schema is also valid under
the release's. The check proves that structurally, for the JSON Schema subset
op-mcp publishes: type (lists included), anyOf, properties, required,
additionalProperties, items, enum, const, format, pattern, and numeric, length
and item-count bounds; against an integer, a bound is read as the inclusive
integer one it equals (exclusiveMinimum 0 is minimum 1). What it can't prove
compatible is reported as breaking, with the reason; it never passes a change
it doesn't understand.

Breaking: a tool or its schema removed; a field removed or renamed; a type
changed (the root's included); a non-null field made nullable; a value added
to an enum or const; a field no longer required; a bound relaxed; an object
closed before now open. Not breaking: a schema published (additive); a new
field, since objects are open (additive); a nullable field made non-null; a
value removed; a bound tightened; descriptions and other annotations.

Input schemas (#458; docs/versioning.md, "The MCP tool interface"): the
same comparison the other way round, compare(new, release), with the wording
inverted (INVERSE): a change is not breaking when every call valid under the
release's schema is also valid under the new one, and still reaches the
tool. Breaking: a parameter, or a field of one, removed or renamed (even
from an object open to other fields: pydantic ignores fields a model doesn't
name), or newly required; a type narrowed; a value removed from an enum or
const; a bound, length, format or pattern added or tightened;
additionalProperties closed; a nullable parameter made non-null; a default
changed or removed (for inputs a default is no annotation: a call that
omits the argument gets it; only the default of a property, not one inside
an anyOf branch, is compared). Not breaking: a new optional parameter
(additive); every widening; a default added. Only the tools in both
snapshots are compared: a removed tool is reported once, on the output
side, and a new tool adds to the contract.

Changes of meaning or unit, notice codes (values of a string field), and
what a parameter's value does are not structural: review catches those.
Tools tagged `experimental` in the release are outside the contract
(docs/versioning.md): their changes, removal included, are listed but never
breaking. A tool stable in the release stays under the contract when it is
tagged experimental later.

A breaking change is marked when a commit in the range (--commits, by default
the merge base with --base, up to HEAD) has "!" before the ":" of its
Conventional Commit type, as in "feat!:" or "feat(news)!:", or a
"BREAKING CHANGE:" or "BREAKING-CHANGE:" footer; or with --allow-breaking.
Only breaking changes this branch introduces need the mark: those already on
the base, marked when they landed, are listed but don't fail the check. A
change is the branch's when it breaks both the release's schema and the
base's (the merge base with --base) at the same field, or at one inside the
other, on the same side (output or input); when the base has no snapshot,
every breaking change is the branch's. An intended input break passes the
same way, through the mark: there is no list of them.

Schema corrections (ADR 0003, condition 4), output schemas only: an entry in
.github/schema-corrections.toml (read from the working tree; the file's header
has the format) names a tool, a field, and the breaking changes at exactly
that field it was reviewed for, as the check reports them; each must only
widen what the field accepts (WIDENINGS). The entry passes those changes
without a mark, reported as a schema correction, when they are the only
breaking changes at the field and the release's schema compared with the new
one finds nothing the field, or a field inside it, no longer accepts;
otherwise it passes nothing. Every other breaking change, at that field or
elsewhere, is unaffected. An entry is stale, and fails the check, when a
change it lists doesn't break the release's schema at its field (the release
has the correction already, or the entry doesn't name the tool, the field or
the change as the check reports them), or when its tool is experimental in
the release.

Exit status: 0 when the check passes, 1 when an unmarked breaking change or a
stale schema correction is found, 2 when it can't run (no release tag, no
snapshot, a bad ref, a malformed schema-corrections file).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

# A JSON value, as json.loads returns it.
type Json = Any
# One schema per tool, by name; None when the tool publishes none.
type Schemas = dict[str, Json | None]

SNAPSHOT = "tests/snapshots/tools_list.json"
CORRECTIONS = ".github/schema-corrections.toml"
CORRECTION_KEYS = frozenset(
    {"tool", "field", "changes", "openproject", "issue", "reason"}
)
OPENPROJECT_VERSION = re.compile(r"^\d+(\.\d+){0,2}$")
PROJECT_URL = re.compile(r"github\.com[:/]LS-Instruments/op-mcp(\.git)?$", re.I)
RELEASE_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
MARKED_SUBJECT = re.compile(r"^[A-Za-z]+(\([^()\r\n]*\))?!:")
MARKED_FOOTER = re.compile(r"^BREAKING[ -]CHANGE:", re.M)

# Keywords that never change which values are valid.
ANNOTATIONS = frozenset(
    {
        "title",
        "description",
        "default",
        "examples",
        "deprecated",
        "readOnly",
        "writeOnly",
        "$comment",
    }
)
# Keywords the comparison understands. Any other keyword (allOf, oneOf, not,
# $ref, patternProperties, ...) in a schema that changed makes it unprovable.
SUPPORTED = frozenset(
    {
        "type",
        "anyOf",
        "properties",
        "required",
        "additionalProperties",
        "items",
        "enum",
        "const",
        "format",
        "pattern",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
    }
)

# The breaking changes that only widen what a field accepts, by Change.what:
# the ones a schema correction (ADR 0003, condition 2) may consist of. Left
# out, though they accept more: "no longer required" and "object opened to
# other fields" (the object around the field changes shape, not the field's
# values), "any value now valid" (every constraint dropped), "values valid
# where none were", "can't prove ...", and every type change but a widening
# or an added type.
WIDENINGS = tuple(
    re.compile(pattern)
    for pattern in (
        r"made nullable",
        r"type widened from .+ to .+",
        r"type \S+ added",
        r"value .+ added",  # to an enum or const
        r"no longer limited to .+",  # an enum or const freed
        r"(lower|upper) bound (relaxed|removed)",
        r"(minLength|maxLength|minItems|maxItems) (relaxed|removed)",
        r"format \S+ removed",
        r"pattern removed",
    )
)


class Kind(StrEnum):
    BREAKING = "breaking"
    ADDITIVE = "additive"
    COMPATIBLE = "not breaking"
    CORRECTION = "correction"  # breaking, passed by a schema correction (ADR 0003)


@dataclass(frozen=True)
class Change:
    path: str  # the field, dotted; "[]" for array items, ".*" for other keys
    kind: Kind
    what: str

    def show(self) -> str:
        return f"{self.path or '(root)'}: {self.what}"


class Unprovable(Exception):
    """The comparison can't decide; the change counts as breaking."""


def _is_annotation(keyword: str) -> bool:
    return keyword in ANNOTATIONS or keyword.startswith("x-")


def _assertions(schema: dict[str, Json]) -> dict[str, Json]:
    return {k: v for k, v in schema.items() if not _is_annotation(k)}


def _check_keywords(schema: dict[str, Json]) -> None:
    for keyword in schema:
        if not _is_annotation(keyword) and keyword not in SUPPORTED:
            raise Unprovable(f"unsupported keyword {keyword}")


def _join(path: str, name: str) -> str:
    return f"{path}.{name}" if path else name


# --- values -------------------------------------------------------------------


def _same(a: Json, b: Json) -> bool:
    """JSON equality: 1 == 1.0, but true != 1."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b, strict=True))
    return bool(a == b)


def _has_type(value: Json, name: str) -> bool:
    match name:
        case "null":
            return value is None
        case "boolean":
            return isinstance(value, bool)
        case "integer":
            if isinstance(value, bool):
                return False
            return isinstance(value, int) or (
                isinstance(value, float) and value.is_integer()
            )
        case "number":
            return isinstance(value, int | float) and not isinstance(value, bool)
        case "string":
            return isinstance(value, str)
        case "array":
            return isinstance(value, list)
        case "object":
            return isinstance(value, dict)
    raise Unprovable(f"unknown type {name!r}")


def _accepts(branch: dict[str, Json], value: Json) -> bool | None:
    """Whether one branch (see _branches) accepts the value; None: can't tell."""
    kind = branch.get("type")
    if kind is not None and not _has_type(value, kind):
        return False
    if "const" in branch and not _same(branch["const"], value):
        return False
    if "enum" in branch and not any(_same(e, value) for e in branch["enum"]):
        return False
    if isinstance(value, int | float) and not isinstance(value, bool):
        lower, upper = _bound(branch, "min"), _bound(branch, "max")
        if lower and (value < lower[0] or (value == lower[0] and lower[1])):
            return False
        if upper and (value > upper[0] or (value == upper[0] and upper[1])):
            return False
    if isinstance(value, str):
        if len(value) < branch.get("minLength", 0):
            return False
        if "maxLength" in branch and len(value) > branch["maxLength"]:
            return False
        if "format" in branch or "pattern" in branch:
            return None
    if isinstance(value, dict | list) and set(branch) - {"type", "enum", "const"}:
        return None
    return True


# --- schemas ------------------------------------------------------------------


def _branches(schema: Json) -> list[dict[str, Json]]:
    """The schema as alternatives: anyOf and type lists split, so each branch
    has at most one type and no anyOf. Annotations are dropped."""
    if schema is True:
        return [{}]
    if schema is False:
        return []
    if not isinstance(schema, dict):
        raise Unprovable(f"not a schema: {schema!r}")
    _check_keywords(schema)
    rest = _assertions(schema)
    if "anyOf" in rest:
        alternatives = rest.pop("anyOf")
        found = []
        for alternative in alternatives:
            for branch in _branches(alternative):
                clash = set(branch) & set(rest)
                if clash:
                    raise Unprovable(f"anyOf next to {', '.join(sorted(clash))}")
                found.extend(_branches({**rest, **branch}))
        return found
    kind = rest.get("type")
    if isinstance(kind, list):
        return [{**rest, "type": name} for name in kind]
    if kind is not None and not isinstance(kind, str):
        raise Unprovable(f"type {kind!r}")
    return [rest]


def _bound(schema: dict[str, Json], side: str) -> tuple[float, bool] | None:
    """The tightest lower ("min") or upper ("max") bound: (value, exclusive)."""
    inclusive, exclusive = (
        ("minimum", "exclusiveMinimum")
        if side == "min"
        else ("maximum", "exclusiveMaximum")
    )
    found: list[tuple[float, bool]] = []
    for keyword, is_exclusive in ((inclusive, False), (exclusive, True)):
        if keyword in schema:
            value = schema[keyword]
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise Unprovable(f"{keyword} {value!r}")
            found.append((value, is_exclusive))
    if not found:
        return None
    sign = 1 if side == "min" else -1
    return max(found, key=lambda b: (sign * b[0], b[1]))


def _integer_bound(
    bound: tuple[float, bool] | None, side: str
) -> tuple[float, bool] | None:
    """An integer's bound, inclusive: exclusiveMinimum 0 is minimum 1."""
    if bound is None:
        return None
    value, exclusive = bound
    if side == "min":
        return (math.floor(value) + 1 if exclusive else math.ceil(value), False)
    return (math.ceil(value) - 1 if exclusive else math.floor(value), False)


def _compare_bounds(
    old: dict[str, Json], new: dict[str, Json], path: str
) -> list[Change]:
    changes = []
    # When the new branch holds integers only, its values meet the old
    # bound exactly when they meet the old bound rounded to integers.
    integers = new.get("type") == "integer"
    for side, word in (("min", "lower"), ("max", "upper")):
        before, after = _bound(old, side), _bound(new, side)
        if integers:
            before, after = _integer_bound(before, side), _integer_bound(after, side)
        if before == after or before is None:
            if before != after:
                changes.append(Change(path, Kind.COMPATIBLE, f"{word} bound added"))
            continue
        if after is None:
            changes.append(Change(path, Kind.BREAKING, f"{word} bound removed"))
            continue
        sign = 1 if side == "min" else -1
        tighter = sign * after[0] > sign * before[0] or (
            after[0] == before[0] and (after[1] or not before[1])
        )
        kind, verb = (
            (Kind.COMPATIBLE, "tightened") if tighter else (Kind.BREAKING, "relaxed")
        )
        changes.append(Change(path, kind, f"{word} bound {verb}"))
    for low, high in (("minLength", "maxLength"), ("minItems", "maxItems")):
        for keyword, sign in ((low, 1), (high, -1)):
            before, after = old.get(keyword), new.get(keyword)
            if before == after:
                continue
            if before is None:
                changes.append(Change(path, Kind.COMPATIBLE, f"{keyword} added"))
            elif after is None:
                changes.append(Change(path, Kind.BREAKING, f"{keyword} removed"))
            elif sign * after >= sign * before:
                changes.append(Change(path, Kind.COMPATIBLE, f"{keyword} tightened"))
            else:
                changes.append(Change(path, Kind.BREAKING, f"{keyword} relaxed"))
    return changes


def _compare_object(
    old: dict[str, Json], new: dict[str, Json], path: str
) -> list[Change]:
    keywords = ("properties", "required", "additionalProperties")
    if not any(k in old or k in new for k in keywords):
        return []
    old_props: dict[str, Json] = old.get("properties", {})
    new_props: dict[str, Json] = new.get("properties", {})
    old_required, new_required = (
        set(old.get("required", [])),
        set(new.get("required", [])),
    )
    old_extra, new_extra = (
        old.get("additionalProperties", True),
        new.get("additionalProperties", True),
    )
    changes: list[Change] = []
    for name in sorted(old_props.keys() - new_props.keys()):
        at = _join(path, name)
        if new_extra is True:
            changes.append(Change(at, Kind.BREAKING, "field removed"))
        elif name in old_required and name not in new_required:
            changes.append(Change(at, Kind.BREAKING, "required field removed"))
        elif new_extra is False or not _breaks(compare(old_props[name], new_extra, at)):
            changes.append(Change(at, Kind.COMPATIBLE, "optional field removed"))
        else:
            changes.append(
                Change(
                    at, Kind.BREAKING, "field removed; additionalProperties allows more"
                )
            )
    for name in sorted(new_props.keys() - old_props.keys()):
        at = _join(path, name)
        if old_extra is True:
            changes.append(Change(at, Kind.ADDITIVE, "field added"))
        elif old_extra is False:
            changes.append(Change(at, Kind.BREAKING, "field added to a closed object"))
        elif _breaks(compare(old_extra, new_props[name], at)):
            changes.append(
                Change(
                    at,
                    Kind.BREAKING,
                    "field added; the old additionalProperties rejects it",
                )
            )
        else:
            changes.append(Change(at, Kind.ADDITIVE, "field added"))
    for name in sorted(old_props.keys() & new_props.keys()):
        changes.extend(compare(old_props[name], new_props[name], _join(path, name)))
    for name in sorted(old_required - new_required):
        if name in new_props:
            changes.append(
                Change(_join(path, name), Kind.BREAKING, "no longer required")
            )
    for name in sorted(new_required - old_required):
        if name in old_props:
            changes.append(Change(_join(path, name), Kind.COMPATIBLE, "now required"))
    opened = (old_extra is not True and new_extra is True) or (
        old_extra is False and new_extra is not False
    )
    closed = (old_extra is True and new_extra is not True) or (
        old_extra is not False and new_extra is False
    )
    if opened:
        changes.append(Change(path, Kind.BREAKING, "object opened to other fields"))
    elif closed:
        changes.append(Change(path, Kind.COMPATIBLE, "object closed to other fields"))
    elif old_extra is not True:
        changes.extend(compare(old_extra, new_extra, _join(path, "*")))
    return changes


def _compare_branch(
    old: dict[str, Json], new: dict[str, Json], path: str
) -> list[Change]:
    """One old branch against one new branch of a compatible type, the new one
    with no enum or const."""
    changes: list[Change] = []
    if "enum" in old or "const" in old:
        values = old["enum"] if "enum" in old else [old["const"]]
        return [
            Change(path, Kind.BREAKING, f"no longer limited to {json.dumps(values)}")
        ]
    if "format" in old and new.get("format") != old["format"]:
        what = (
            f"format changed from {old['format']} to {new['format']}"
            if "format" in new
            else f"format {old['format']} removed"
        )
        changes.append(Change(path, Kind.BREAKING, what))
    elif "format" in new and "format" not in old:
        changes.append(Change(path, Kind.COMPATIBLE, f"format {new['format']} added"))
    if "pattern" in old and new.get("pattern") != old["pattern"]:
        what = "pattern changed" if "pattern" in new else "pattern removed"
        changes.append(Change(path, Kind.BREAKING, what))
    elif "pattern" in new and "pattern" not in old:
        changes.append(Change(path, Kind.COMPATIBLE, "pattern added"))
    changes.extend(_compare_bounds(old, new, path))
    changes.extend(_compare_object(old, new, path))
    if "items" in old or "items" in new:
        changes.extend(
            compare(old.get("items", True), new.get("items", True), f"{path}[]")
        )
    return changes


def _type_fits(new: str | None, old: str | None) -> bool:
    return old is None or new == old or (new == "integer" and old == "number")


def _covers(new: str | None, old: str | None) -> bool:
    """Whether every value of type `old` has type `new`."""
    return new is None or new == old or (new == "number" and old == "integer")


def _type_change(
    old: list[dict[str, Json]], new: list[dict[str, Json]], kind: str | None
) -> str:
    """What a new branch of type `kind` that fits no old branch does: widen an
    old type, add a type while every old one stays, or change the type."""
    old_types = {b.get("type") for b in old} - {"null"}
    new_types = {b.get("type") for b in new} - {"null"}
    was, now = _types(old), kind or "any type"
    if kind is None or not all(
        any(_covers(n, o) for n in new_types) for o in old_types
    ):
        return f"type changed from {was} to {now}"
    if any(_covers(kind, o) for o in old_types):
        return f"type widened from {was} to {now}"
    return f"type {now} added"


def _types(branches: Iterable[dict[str, Json]]) -> str:
    names = sorted({b.get("type") or "any" for b in branches} - {"null"})
    return " or ".join(names) or "null"


def _breaks(changes: Iterable[Change]) -> bool:
    return any(c.kind is Kind.BREAKING for c in changes)


def _accepted(branches: list[dict[str, Json]], value: Json) -> bool | None:
    results = [_accepts(b, value) for b in branches]
    if any(r is True for r in results):
        return True
    return None if None in results else False


def _compare_branches(
    old: list[dict[str, Json]], new: list[dict[str, Json]], path: str
) -> list[Change]:
    changes: list[Change] = []
    old_null, new_null = _accepted(old, None), _accepted(new, None)
    if new_null is not False and old_null is not True:
        why = "made nullable" if old_null is False else "can't prove null was valid"
        changes.append(Change(path, Kind.BREAKING, why))
    elif old_null is True and new_null is False:
        changes.append(Change(path, Kind.COMPATIBLE, "no longer nullable"))

    old_values = [
        v
        for b in old
        for v in (b.get("enum") or ([b["const"]] if "const" in b else []))
    ]
    new_values: list[Json] = []
    for branch in new:
        if branch.get("type") == "null":
            continue
        if "enum" in branch or "const" in branch:
            values = branch["enum"] if "enum" in branch else [branch["const"]]
            new_values.extend(values)
            for value in values:
                if value is None:
                    continue  # nullability, above
                accepted = _accepted(old, value)
                if accepted is None:
                    why = f"can't prove {json.dumps(value)} was valid"
                    changes.append(Change(path, Kind.BREAKING, why))
                elif not accepted:
                    why = f"value {json.dumps(value)} added"
                    changes.append(Change(path, Kind.BREAKING, why))
            continue
        kind = branch.get("type")
        fits = sorted(
            (
                b
                for b in old
                if b.get("type") != "null" and _type_fits(kind, b.get("type"))
            ),
            key=lambda b: b.get("type") != kind,  # the same type first
        )
        if not fits:
            what = _type_change(old, new, kind)
            if not path:
                what = f"root shape changed: {what}"
            changes.append(Change(path, Kind.BREAKING, what))
            continue
        tries = [_compare_branch(b, branch, path) for b in fits]
        fine = [t for t in tries if not _breaks(t)]
        # Of the branches that fit, the one that also fits read the other way
        # round (invert): on the input side, a field another branch lacks or
        # a default it changes breaks, so the order of anyOf mustn't choose.
        changes.extend(
            min(fine, key=lambda t: sum(_breaks([invert(c)]) for c in t))
            if fine
            else tries[0]
        )
    for value in old_values if new_values else []:
        if value is not None and not any(_same(value, v) for v in new_values):
            what = f"value {json.dumps(value)} removed"
            changes.append(Change(path, Kind.COMPATIBLE, what))
    return list(dict.fromkeys(changes))


def compare(old: Json, new: Json, path: str = "") -> list[Change]:
    """How a schema changed: every change, each classified. Breaking unless
    every value valid under `new` is provably valid under `old`."""
    if _same(old, new):
        return []
    changes: list[Change] = []
    if isinstance(old, dict) and isinstance(new, dict):
        for keyword in sorted(k for k in old.keys() | new.keys() if _is_annotation(k)):
            if keyword in old and keyword in new and _same(old[keyword], new[keyword]):
                continue
            verb = (
                "changed"
                if keyword != "default" or (keyword in old and keyword in new)
                else "added"
                if keyword in new
                else "removed"
            )
            changes.append(Change(path, Kind.COMPATIBLE, f"{keyword} {verb}"))
        if old.get("$schema") != new.get("$schema"):
            return [*changes, Change(path, Kind.BREAKING, "$schema changed")]
        old = {k: v for k, v in old.items() if k != "$schema"}
        new = {k: v for k, v in new.items() if k != "$schema"}
        if _same(_assertions(old), _assertions(new)):
            return changes  # only annotations changed here
    if old is True or (isinstance(old, dict) and not _assertions(old)):
        return changes  # the old schema accepted anything
    if old is False:
        return [*changes, Change(path, Kind.BREAKING, "values valid where none were")]
    if new is False:
        return changes  # the new one accepts nothing
    if new is True or (isinstance(new, dict) and not _assertions(new)):
        return [*changes, Change(path, Kind.BREAKING, "any value now valid")]
    try:
        changes.extend(_compare_branches(_branches(old), _branches(new), path))
    except Unprovable as error:
        changes.append(Change(path, Kind.BREAKING, f"can't prove compatible: {error}"))
    return changes


def _exempt(change: Change) -> Change:
    """A change to a tool that was experimental: listed, never breaking."""
    if change.kind is not Kind.BREAKING:
        return change
    return Change(
        change.path, Kind.COMPATIBLE, f"{change.what} (experimental in the release)"
    )


def compare_tools(
    old: Schemas | None, new: Schemas, experimental: Collection[str] = frozenset()
) -> dict[str, list[Change]]:
    """Every tool's changes, by name. `old` is None when the release had no
    snapshot: then no tool published a schema, and removals can't be seen.
    `experimental`: the tools tagged experimental in `old`, outside the
    contract, so none of their changes is breaking."""
    found: dict[str, list[Change]] = {}
    for name in sorted((old or {}).keys() - new.keys()):
        found[name] = [Change("", Kind.BREAKING, "tool removed")]
    for name, schema in new.items():
        before = (old or {}).get(name)
        if before is None and schema is None:
            continue
        if before is None:
            changes = [Change("", Kind.ADDITIVE, "output schema published")]
        elif schema is None:
            changes = [Change("", Kind.BREAKING, "output schema removed")]
        else:
            changes = compare(before, schema)
        if changes:
            found[name] = changes
    return {
        name: [_exempt(c) for c in cs] if name in experimental else cs
        for name, cs in found.items()
    }


# --- input schemas (#458) -----------------------------------------------------

# How compare(new, release) words a change, read the other way round: each
# pattern fullmatches Change.what, the template takes its groups, {noun} (a
# "parameter" at the top level, else a "field") and {children} (what an
# object at the path holds: "parameters" at the root, else "fields"); the
# kind, when given, replaces the change's. compare() calls a field present
# only in its first schema "removed", so a parameter the new schema adds
# comes back as removed, and the other way round.
LIMITS = "(lower bound|upper bound|minLength|maxLength|minItems|maxItems)"
INVERSE: tuple[tuple[re.Pattern[str], str, Kind | None], ...] = tuple(
    (re.compile(pattern), template, kind)
    for pattern, template, kind in (
        # A default is no annotation for a caller: one that omits the
        # argument gets it.
        (r"default added", "default removed", Kind.BREAKING),
        (r"default removed", "default added", None),
        (r"default changed", "default changed", Kind.BREAKING),
        (r"(\S+) changed", "{0} changed", None),  # annotations, pattern, $schema
        (r"can't prove compatible: (.+)", "can't prove compatible: {0}", None),
        (r"values valid where none were", "no value valid any more", None),
        (r"any value now valid", "limited where any value was valid", None),
        (r"made nullable", "no longer nullable", None),
        (r"no longer nullable", "made nullable", None),
        (r"can't prove (.+) was valid", "can't prove {0} is still valid", None),
        (r"value (.+) added", "value {0} removed", None),
        (r"value (.+) removed", "value {0} added", None),
        (r"type changed from (.+) to (.+)", "type changed from {1} to {0}", None),
        (r"type widened from (.+) to (.+)", "type narrowed from {1} to {0}", None),
        (r"type (\S+) added", "type {0} removed", None),
        (r"no longer limited to (.+)", "now limited to {0}", None),
        (r"format changed from (\S+) to (\S+)", "format changed from {1} to {0}", None),
        (r"format (\S+) removed", "format {0} added", None),
        (r"format (\S+) added", "format {0} removed", None),
        (r"pattern removed", "pattern added", None),
        (r"pattern added", "pattern removed", None),
        *(
            (rf"{LIMITS} {verb}", f"{{0}} {inverse}", None)
            for verb, inverse in (
                ("added", "removed"),
                ("removed", "added"),
                ("tightened", "relaxed"),
                ("relaxed", "tightened"),
            )
        ),
        (
            r"field removed",
            "{noun} added; the release accepted any value under its name",
            None,
        ),
        (r"required field removed", "required {noun} added", None),
        (r"optional field removed", "optional {noun} added", Kind.ADDITIVE),
        (
            r"field removed; additionalProperties allows more",
            "{noun} added; it accepts less than the release's additionalProperties",
            None,
        ),
        # The new object still takes the value, as one of its other fields,
        # but pydantic ignores a field a model doesn't name.
        (
            r"field added",
            "{noun} removed; the new schema takes it only as an unnamed field",
            Kind.BREAKING,
        ),
        (r"field added to a closed object", "{noun} removed", None),
        (
            r"field added; the old additionalProperties rejects it",
            "{noun} removed; the new additionalProperties rejects some of its values",
            None,
        ),
        (r"no longer required", "now required", None),
        (r"now required", "no longer required", None),
        (r"object opened to other fields", "closed to other {children}", None),
        (r"object closed to other fields", "opened to other {children}", None),
    )
)
ROOT_SHAPE = "root shape changed: "


def invert(change: Change) -> Change:
    """A change compare(new, release) found, worded and classified for an
    input schema: what the release's schema accepted that the new one
    doesn't is breaking."""
    what, root = change.what, ""
    if what.startswith(ROOT_SHAPE):
        what, root = what.removeprefix(ROOT_SHAPE), ROOT_SHAPE
    top = bool(change.path) and not re.search(r"[.\[]", change.path)
    for pattern, template, kind in INVERSE:
        if match := pattern.fullmatch(what):
            text = template.format(
                *match.groups(),
                noun="parameter" if top else "field",
                children="parameters" if not change.path else "fields",
            )
            return Change(change.path, kind or change.kind, root + text)
    # Not reached by what compare() reports; tests/test_schema_compat.py
    # checks every wording it has. The classification still holds.
    return Change(change.path, change.kind, f"{change.what} (read the other way)")


def compare_inputs(
    old: Schemas | None, new: Schemas, experimental: Collection[str] = frozenset()
) -> dict[str, list[Change]]:
    """Every tool's input-schema changes, by name: breaking when the new
    schema accepts less than `old`'s, so compare(new, old), inverted. Only
    the tools in both: a removed tool is the output side's "tool removed",
    a new one adds to the contract. `experimental` as in compare_tools."""
    found: dict[str, list[Change]] = {}
    for name, schema in new.items():
        before = (old or {}).get(name)
        if before is None:
            continue
        if schema is None:
            changes = [Change("", Kind.BREAKING, "input schema removed")]
        else:
            changes = [invert(c) for c in compare(schema, before)]
        if changes:
            found[name] = (
                [_exempt(c) for c in changes] if name in experimental else changes
            )
    return found


# --- the snapshot -------------------------------------------------------------

# Reads a file by its path in the repository; None when there is no such file.
type Reader = Callable[[str], str | None]


@dataclass(frozen=True)
class Snapshot:
    """What the check needs of a tools/list snapshot."""

    schemas: Schemas  # each tool's output schema, or None, by tool name
    experimental: frozenset[str] = frozenset()  # the tools tagged experimental
    inputs: Schemas = field(default_factory=dict)  # each tool's input schema


def load_snapshot(read: Reader) -> Snapshot | None:
    """The tools/list snapshot; None when there is none. The one place that
    knows the snapshot's layout."""
    text = read(SNAPSHOT)
    if text is None:
        return None
    tools = json.loads(text)
    return Snapshot(
        schemas={tool["name"]: tool.get("outputSchema") for tool in tools},
        inputs={tool["name"]: tool.get("inputSchema") for tool in tools},
        experimental=frozenset(
            tool["name"]
            for tool in tools
            if "experimental"
            in (tool.get("_meta") or {}).get("fastmcp", {}).get("tags", [])
        ),
    )


# --- schema corrections (ADR 0003) ---------------------------------------------


@dataclass(frozen=True)
class Correction:
    """An entry of the schema-corrections file."""

    tool: str
    field: str  # as the check reports it, e.g. items[].title
    changes: tuple[str, ...]  # the field's breaking changes, as it reports them
    openproject: str  # the OpenProject version that sent the value
    issue: int  # the GitHub issue with the evidence
    reason: str

    def show(self) -> str:
        return f"{self.tool}: {self.field} (#{self.issue})"


def _widens(what: str) -> bool:
    """Whether a breaking change, by Change.what, only widens its field."""
    return any(pattern.fullmatch(what) for pattern in WIDENINGS)


def load_corrections(read: Reader) -> list[Correction]:
    """The schema corrections; none when there is no file. ValueError names
    what is wrong with a malformed one."""
    text = read(CORRECTIONS)
    if text is None:
        return []
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{CORRECTIONS}: not TOML: {error}") from error
    unknown = sorted(set(data) - {"correction"})
    if unknown:
        raise ValueError(
            f"{CORRECTIONS}: unknown keys {unknown}; each entry is a [[correction]]"
        )
    tables = data.get("correction", [])
    if not isinstance(tables, list):
        raise ValueError(f"{CORRECTIONS}: each entry is a [[correction]] table")
    corrections: list[Correction] = []
    for number, entry in enumerate(tables, start=1):
        where = f"{CORRECTIONS}, correction {number}"
        if not isinstance(entry, dict):
            raise ValueError(f"{where}: each entry is a [[correction]] table")
        missing = sorted(CORRECTION_KEYS - set(entry))
        extra = sorted(set(entry) - CORRECTION_KEYS)
        if missing or extra:
            raise ValueError(f"{where}: missing keys {missing}, unknown keys {extra}")
        for key in ("tool", "field", "reason"):
            if not isinstance(entry[key], str) or not entry[key].strip():
                raise ValueError(f"{where}: {key} must be a non-empty string")
        changes = entry["changes"]
        if (
            not isinstance(changes, list)
            or not changes
            or not all(isinstance(c, str) and c.strip() for c in changes)
        ):
            raise ValueError(
                f"{where}: changes must list the field's breaking changes as "
                'the check reports them, as ["made nullable"]'
            )
        for what in changes:
            if not _widens(what):
                raise ValueError(
                    f"{where}: {what!r} is not a widening a schema correction "
                    "may consist of (ADR 0003, condition 2)"
                )
        if len(set(changes)) < len(changes):
            raise ValueError(f"{where}: changes lists a change twice")
        version = entry["openproject"]
        if not isinstance(version, str) or not OPENPROJECT_VERSION.match(version):
            raise ValueError(
                f'{where}: openproject must be a version string, as "16.4.1"'
            )
        issue = entry["issue"]
        if type(issue) is not int or issue < 1:
            raise ValueError(f"{where}: issue must be an issue number, as 123")
        correction = Correction(
            entry["tool"],
            entry["field"],
            tuple(changes),
            version,
            issue,
            entry["reason"],
        )
        if any(
            (c.tool, c.field) == (correction.tool, correction.field)
            for c in corrections
        ):
            raise ValueError(
                f"{where}: {correction.tool} {correction.field} is listed twice"
            )
        corrections.append(correction)
    return corrections


def _within(path: str, field: str) -> bool:
    """Whether a path is the field or inside it."""
    return path == field or path.startswith((f"{field}.", f"{field}["))


@dataclass(frozen=True)
class Corrected:
    """The changes with the schema corrections applied, and the entries that
    pass nothing."""

    found: dict[str, list[Change]]  # the passed changes as Kind.CORRECTION
    stale: list[tuple[Correction, str]]  # to remove, and why
    refused: list[tuple[Correction, str]]  # their field changed in more ways


def apply_corrections(
    found: dict[str, list[Change]],
    old: Schemas | None,
    new: Schemas,
    corrections: Iterable[Correction],
    experimental: Collection[str] = frozenset(),
) -> Corrected:
    """Pass the breaking changes each entry covers (see the module's
    docstring). `found` is what compare_tools(old, new, experimental) found."""
    found = {tool: list(changes) for tool, changes in found.items()}
    stale: list[tuple[Correction, str]] = []
    refused: list[tuple[Correction, str]] = []
    for entry in corrections:
        if entry.tool in experimental:
            why = "the tool is experimental in the release, outside the contract"
            stale.append((entry, why))
            continue
        changes = found.get(entry.tool, [])
        at_field = [
            i
            for i, c in enumerate(changes)
            if c.kind is Kind.BREAKING and c.path == entry.field
        ]
        reported = {changes[i].what for i in at_field}
        missing = [what for what in entry.changes if what not in reported]
        if missing:
            why = (
                f"against the release, the check reports no {'; '.join(missing)} "
                "at this field: the release has the correction already, or the "
                "entry doesn't name the tool, the field or the change as the "
                "check reports them"
            )
            stale.append((entry, why))
            continue
        others = [
            changes[i].what for i in at_field if changes[i].what not in entry.changes
        ]
        # The other way round: what the release's schema accepts that the new
        # one doesn't, at the field or inside it. Both schemas exist, as a
        # field breaks.
        before, after = (old or {})[entry.tool], new[entry.tool]
        narrowed = [
            c.what
            for c in compare(after, before)
            if c.kind is Kind.BREAKING and _within(c.path, entry.field)
        ]
        if others or narrowed:
            why = (
                f"the field changed in more ways than the entry lists: "
                f"{'; '.join(others)}"
                if others
                else "the field also accepts less than in the release (the "
                f"release's schema against the new one: {'; '.join(narrowed)})"
            )
            refused.append((entry, why))
            continue
        for i in at_field:
            change = changes[i]
            what = f"{change.what}: schema correction (ADR 0003, #{entry.issue})"
            changes[i] = Change(change.path, Kind.CORRECTION, what)
    return Corrected(found, stale, refused)


# --- git ----------------------------------------------------------------------


class GitError(Exception):
    pass


@dataclass(frozen=True)
class Git:
    cwd: Path

    def run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        done = subprocess.run(
            ["git", *args],
            cwd=self.cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if check and done.returncode:
            raise GitError(f"git {' '.join(args)}: {done.stderr.strip()}")
        return done

    def out(self, *args: str) -> str:
        return self.run(*args).stdout.strip()

    def commit(self, ref: str) -> str | None:
        done = self.run(
            "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False
        )
        return done.stdout.strip() if done.returncode == 0 else None

    def reader(self, ref: str) -> Reader:
        def read(path: str) -> str | None:
            if self.run("cat-file", "-e", f"{ref}:{path}", check=False).returncode:
                return None
            return self.run("show", f"{ref}:{path}").stdout

        return read


def last_release(git: Git) -> str | None:
    """The highest final release tag (vX.Y.Z) reachable from HEAD."""
    tags = git.out("tag", "--merged", "HEAD", "--list", "v*").split()
    releases = [
        (tuple(map(int, m.groups())), t) for t in tags if (m := RELEASE_TAG.match(t))
    ]
    return max(releases)[1] if releases else None


def default_base(git: Git) -> str:
    """main on the project's remote (whatever its name), else origin/main."""
    for line in git.out("remote", "-v").splitlines():
        name, url, *_ = line.split()
        if PROJECT_URL.search(url):
            return f"{name}/main"
    return "origin/main"


def is_marked(message: str) -> bool:
    """Whether a commit message marks a breaking change (Conventional Commits)."""
    subject, _, body = message.strip().partition("\n")
    return bool(MARKED_SUBJECT.match(subject) or MARKED_FOOTER.search(body))


def marking_commits(git: Git, commits: str, release: str) -> list[str]:
    """The commits in the range, and not in the release, that mark a breaking
    change: "sha subject". A mark already released doesn't count again."""
    log = git.out("log", "--format=%h %B%x1e", commits, f"^{release}")
    marked = []
    for entry in log.split("\x1e"):
        sha, _, message = entry.strip().partition(" ")
        if sha and is_marked(message):
            marked.append(f"{sha} {message.strip().splitlines()[0]}")
    return marked


def working_tree(root: Path) -> Reader:
    def read(path: str) -> str | None:
        file = root / path
        return file.read_text(encoding="utf-8") if file.is_file() else None

    return read


# --- the check ----------------------------------------------------------------

OUTPUT, INPUT = "output", "input"
# The changes found, by side (OUTPUT, INPUT), then by tool.
type Found = dict[str, dict[str, list[Change]]]


def _breaking(found: dict[str, list[Change]]) -> list[tuple[str, Change]]:
    return [(t, c) for t, cs in found.items() for c in cs if c.kind is Kind.BREAKING]


def _related(a: str, b: str) -> bool:
    """Whether two paths are the same field, or one is inside the other."""
    short, long = sorted((a, b), key=len)
    return not short or long == short or long.startswith((f"{short}.", f"{short}["))


def introduced(
    since_release: dict[str, list[Change]], since_base: dict[str, list[Change]]
) -> list[tuple[str, Change]]:
    """The breaking changes a branch introduces: those against the base (as
    compare_tools reports them) at a field that also breaks against the
    release. One that breaks only the base's schema keeps the release's
    contract; one that breaks only the release's was on the base already.
    Decided by field, not by message, as the same message can describe two
    different breaks of one field."""
    against_release = _breaking(since_release)
    return [
        (tool, change)
        for tool, change in _breaking(since_base)
        if any(t == tool and _related(change.path, c.path) for t, c in against_release)
    ]


def check(args: argparse.Namespace, git: Git, say: Callable[[str], None]) -> int:
    root = Path(git.out("rev-parse", "--show-toplevel"))
    corrections = load_corrections(working_tree(root))
    release = args.against or last_release(git)
    if release is None:
        raise GitError(
            "no release tag vX.Y.Z reachable from HEAD: fetch the tags "
            "(in CI, checkout with fetch-depth: 0) or pass --against REF"
        )
    if git.commit(release) is None:
        raise GitError(f"{release} is not a commit")
    new = load_snapshot(working_tree(root))
    if new is None:
        raise GitError(f"no {SNAPSHOT} in the working tree")
    old = load_snapshot(git.reader(release))

    say(f"Output schemas: {release} (the last release) against the working tree")
    if old is None:
        say(
            f"{release} has no {SNAPSHOT}: no tool published an output schema "
            "in that release, so every schema published now is additive."
        )
    exempt = old.experimental if old else frozenset()
    old_schemas = old.schemas if old else None
    corrected = apply_corrections(
        compare_tools(old_schemas, new.schemas, exempt),
        old_schemas,
        new.schemas,
        corrections,
        exempt,
    )
    found = {
        OUTPUT: corrected.found,
        INPUT: compare_inputs(old.inputs if old else None, new.inputs, exempt),
    }
    _show(found[OUTPUT], "\nNo output schema changed.", say)
    say(f"\nInput schemas: {release} against the working tree")
    if old is None:
        say(f"{release} has no {SNAPSHOT}: no input schema to compare with.")
    else:
        _show(found[INPUT], "\nNo input schema changed.", say)
    say(
        "\nLeft to review: changes of meaning or unit, notice codes (values of a "
        "string field), and what a parameter's value does are not structural, "
        "so this check doesn't see them."
    )
    if corrected.refused:
        say(f"\nSchema corrections in {CORRECTIONS} that pass nothing (ADR 0003):")
        for entry, why in corrected.refused:
            say(f"  {entry.show()}: {why}")

    status = _verdict(args, git, release, found, new, say)
    if corrected.stale:
        say(
            f"\nFailed: {len(corrected.stale)} stale schema correction(s) in "
            f"{CORRECTIONS} (ADR 0003); remove the entry, or correct it:"
        )
        for entry, why in corrected.stale:
            say(f"  {entry.show()}: {why}")
        return 1
    return status


def _show(
    found: dict[str, list[Change]], none: str, say: Callable[[str], None]
) -> None:
    for tool, changes in found.items():
        say(f"\n{tool}")
        for change in changes:
            say(f"  {change.kind:<13} {change.show()}")
    if not found:
        say(none)


def _verdict(
    args: argparse.Namespace,
    git: Git,
    release: str,
    found: Found,
    new: Snapshot,
    say: Callable[[str], None],
) -> int:
    """Whether the breaking changes left after the schema corrections are
    allowed: 0, or 1."""
    breaking = [
        (f"{tool} ({side})", change)
        for side, by_tool in found.items()
        for tool, change in _breaking(by_tool)
    ]
    if not breaking:
        say("\nPassed: no breaking change.")
        return 0
    if args.allow_breaking:
        say(
            f"\nPassed: {len(breaking)} breaking change(s), allowed by --allow-breaking."
        )
        return 0

    base_ref = args.base or default_base(git)
    if git.commit(base_ref) is None:
        raise GitError(f"base {base_ref} is not a commit: pass --base REF")
    base = git.out("merge-base", base_ref, "HEAD")
    at_base = load_snapshot(git.reader(base))
    # Against the base, every tool is under the contract: the exemption is the
    # release's, and introduced() keeps only what breaks the release too.
    if at_base is None:
        ours = breaking
    else:
        since_base = {
            OUTPUT: compare_tools(at_base.schemas, new.schemas),
            INPUT: compare_inputs(at_base.inputs, new.inputs),
        }
        ours = [
            (f"{tool} ({side})", change)
            for side in found
            for tool, change in introduced(found[side], since_base[side])
        ]
    commits = args.commits or f"{base}..HEAD"
    say(
        f"\n{len(breaking)} breaking change(s) against {release}; this branch "
        f"introduces {len(ours)} against the base ({base_ref}, {base[:12]})"
        + (":" if ours else ".")
    )
    for tool, change in ours:
        say(f"  {tool}: {change.show()}")
    if not ours:
        say("Passed: the base already had them; its pull requests were checked.")
        return 0
    marks = marking_commits(git, commits, release)
    if marks:
        say(f"Passed: marked as breaking in {commits} by:")
        for mark in marks:
            say(f"  {mark}")
        return 0
    say(
        f"Failed: no commit in {commits} marks a breaking change. If the change "
        "is meant, mark a commit (feat!: or feat(<area>)!:, or a 'BREAKING "
        "CHANGE:' footer) and see ADR 0002, D2; otherwise make the change "
        "compatible."
    )
    return 1


def main(argv: Sequence[str] | None = None, cwd: Path | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare output and input schemas with the last release "
        "(ADR 0002, D2; #458)."
    )
    parser.add_argument(
        "--against",
        metavar="REF",
        help="the release to compare with (default: "
        "the highest vX.Y.Z tag reachable from HEAD)",
    )
    parser.add_argument(
        "--base",
        metavar="REF",
        help="the branch merged into (default: main on "
        "the LS-Instruments/op-mcp remote, else origin/main)",
    )
    parser.add_argument(
        "--commits",
        metavar="RANGE",
        help="the commits that may mark a breaking "
        "change (default: the merge base with --base..HEAD)",
    )
    parser.add_argument(
        "--allow-breaking",
        action="store_true",
        help="pass even with an unmarked breaking change",
    )
    args = parser.parse_args(argv)
    try:
        return check(args, Git(cwd or Path.cwd()), print)
    except (GitError, ValueError) as error:
        print(f"schema_compat: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
