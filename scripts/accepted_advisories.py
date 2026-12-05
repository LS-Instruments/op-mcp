"""The advisories the audit gates accept (#271): .github/accepted-advisories.toml.

Used by .github/workflows/audit.yml; standard library only.

    python scripts/accepted_advisories.py check
        Fails if the file is malformed or an entry has expired.
    python scripts/accepted_advisories.py pip-audit-args
        Prints pip-audit's --ignore-vuln options, one word per line, for the
        entries whose scope includes "python".
    python scripts/accepted_advisories.py grype-config
        Prints a Grype configuration (JSON, which is YAML) that ignores the
        entries whose scope includes "image", by ID and by alias.

An expired entry fails `check`, so the gates fail until it is renewed or
removed; `pip-audit-args` and `grype-config` leave it out.
"""

from __future__ import annotations

import datetime
import json
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / ".github" / "accepted-advisories.toml"
SCOPES = frozenset({"python", "image"})
FIELDS = frozenset({"id", "package", "scope", "reason", "expires"})


@dataclass(frozen=True)
class Advisory:
    id: str
    package: str
    scope: frozenset[str]
    reason: str
    expires: datetime.date


def load(path: Path | None = None) -> list[Advisory]:
    """The entries, or ValueError naming what is wrong with the file."""
    data = tomllib.loads((path or FILE).read_text(encoding="utf-8"))
    if set(data) - {"advisory"}:
        raise ValueError(f"unknown keys: {sorted(set(data) - {'advisory'})}")
    entries = []
    for number, entry in enumerate(data.get("advisory", []), start=1):
        where = f"advisory {number}"
        if set(entry) != FIELDS:
            missing, extra = FIELDS - set(entry), set(entry) - FIELDS
            raise ValueError(
                f"{where}: missing {sorted(missing)}, unknown {sorted(extra)}"
            )
        for key in ("id", "package", "reason"):
            if not isinstance(entry[key], str) or not entry[key].strip():
                raise ValueError(f"{where}: {key} must be a non-empty string")
        scope = entry["scope"]
        if not isinstance(scope, list) or not scope or not set(scope) <= SCOPES:
            raise ValueError(f"{where}: scope must list some of {sorted(SCOPES)}")
        expires = entry["expires"]
        if type(expires) is not datetime.date:
            raise ValueError(f"{where}: expires must be a date (2027-03-01)")
        entries.append(
            Advisory(
                entry["id"],
                entry["package"],
                frozenset(scope),
                entry["reason"],
                expires,
            )
        )
    ids = [entry.id for entry in entries]
    if len(ids) != len(set(ids)):
        raise ValueError("an id is listed twice")
    return entries


def expired(entries: list[Advisory], today: datetime.date) -> list[Advisory]:
    return [entry for entry in entries if entry.expires <= today]


def active(entries: list[Advisory], scope: str, today: datetime.date) -> list[Advisory]:
    return [
        entry for entry in entries if scope in entry.scope and entry.expires > today
    ]


def main(argv: list[str]) -> int:
    today = datetime.datetime.now(datetime.UTC).date()
    if len(argv) != 1 or argv[0] not in {"check", "pip-audit-args", "grype-config"}:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        entries = load()
    except (ValueError, tomllib.TOMLDecodeError) as error:
        print(f"::error file={FILE.name}::{error}")
        return 1
    if argv[0] == "check":
        for entry in expired(entries, today):
            print(
                f"::error file={FILE.name}::{entry.id} ({entry.package}) expired on "
                f"{entry.expires}: fix it, or renew it with a new reason."
            )
        for entry in entries:
            print(
                f"Accepted until {entry.expires}: {entry.id} ({entry.package}): {entry.reason}"
            )
        return 1 if expired(entries, today) else 0
    if argv[0] == "pip-audit-args":
        for entry in active(entries, "python", today):
            print("--ignore-vuln")
            print(entry.id)
        return 0
    rules = [
        {"vulnerability": entry.id, "include-aliases": True, "reason": entry.reason}
        for entry in active(entries, "image", today)
    ]
    print(json.dumps({"ignore": rules}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
