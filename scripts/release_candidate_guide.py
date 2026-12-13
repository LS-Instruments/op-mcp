"""The step-by-step guide to the person's part of a release candidate's test
(#566).

Rendered from the templates in release_candidate_guide/, beside this script:

- `full.md`: every run, on macOS and Windows 11, Chat and Cowork, the
  extension and the manual configuration, and the skill on claude.ai;
- `short.md`: the short plan, for a patch release whose Claude Desktop
  extension (`bundle/`) and skill are unchanged since the last release (only
  their version lines may differ): the extension update, one list prompt,
  and the checks of what changed.

In a template, `{{> name.md}}` includes another file of that folder, and
`{{name}}` is a value (`values`). Part 4, the checks of what changed, comes
from `.release/X.Y.ZrcN/what-changed.md`, which may use the same values;
`what-changed.md` in the folder is its stub, which says it isn't written yet.

`release_candidate.py prepare` posts the guide on the candidate's test plan
with placeholders where the test OpenProject's numbers go;
`release_candidate.py test X.Y.ZrcN --only client-check --post` posts it
again with them, once it has set that OpenProject up; `release_candidate.py
guide` renders it (and posts it with `--post`).

Standard library only, besides git and gh, run through the caller's runner.
"""

from __future__ import annotations

import ipaddress
import json
import re
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / "release_candidate_guide"
VARIANTS = ("full", "short")
STUB = "what-changed.md"
NOT_WRITTEN = "<!-- what-changed: not written -->"
PLAN_TEMPLATE = Path(".github/ISSUE_TEMPLATE/release-candidate-test-plan.md")
# What the short plan may differ in, besides the version lines.
UNCHANGED_PATHS = ("bundle", "plugins/op-mcp/skills")
VERSION_LINE = r'^[[:space:]]*"?version"?[[:space:]]*[:=]'
# One comment holds at most 65,536 characters: a longer guide is posted in
# parts, split before a "## Part" heading.
LIMIT = 60_000

_INCLUDE = re.compile(r"\{\{> ([a-z0-9_-]+\.md)\}\}")
_VALUE = re.compile(r"\{\{([a-z_]+)\}\}")
_CANDIDATE = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)rc([1-9][0-9]*)"
)

# Guides are posted only on an issue of this repository: the test plan.
ISSUE_URL = re.compile(r"https://github\.com/LS-Instruments/op-mcp/issues/[1-9][0-9]*")

# (command) -> (exit status, stdout, stderr)
Run = Callable[[list[str]], tuple[int, str, str]]


class GuideError(Exception):
    """The guide can't be rendered or posted; the message says why."""


def _parts(version: str) -> re.Match[str]:
    match = _CANDIDATE.fullmatch(version)
    if not match:
        raise GuideError(f"{version!r} is not a release candidate X.Y.ZrcN.")
    return match


_COMPONENT = r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*"
_HOST_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
# An image reference as Docker reads one, with a tag, a digest or both:
# `[registry/]name[:tag][@sha256:…]`. A first component followed by a slash
# is a registry when it has a dot or a port, or is localhost (Docker's own
# rule, as public_image's): one that isn't a host name (`my_reg.corp`) is
# refused, never read as part of the name. Never a leading `-`, which docker
# would read as an option.
IMAGE = re.compile(
    rf"(?:(?P<registry>localhost(?::\d+)?|{_HOST_LABEL}(?:\.{_HOST_LABEL})+(?::\d+)?"
    rf"|{_HOST_LABEL}:\d+)/|(?![^/]*[.:][^/]*/|localhost/))"
    rf"(?P<name>{_COMPONENT}(?:/{_COMPONENT})*)"
    r"(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}(?:@sha256:[0-9a-f]{64})?|@sha256:[0-9a-f]{64})"
)


def public_image(image: str) -> str:
    """An image name as posted: a registry of its own (Docker's rule: what
    comes before the first slash, when it has a dot or a port, or is
    localhost) becomes a placeholder, since it names the organisation's
    network; Docker Hub's names are shown. The same rule as IMAGE's."""
    first, slash, rest = image.partition("/")
    if slash and ("." in first or ":" in first or first == "localhost"):
        return f"<registry>/{rest}"
    return image


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def public(seeded: dict[str, object]) -> dict[str, object]:
    """The test OpenProject's numbers as posted on GitHub: an address on the
    network stays a placeholder (CLAUDE.md, "Public repository"), only
    loopback is shown, whether it comes as the address or in the URL; so
    does a private registry in the image's name. Returns ``seeded`` itself
    when nothing is hidden."""
    hosts = []
    if "address" in seeded:
        hosts.append(str(seeded["address"]))
    if "url" in seeded:
        hosts.append(urlsplit(str(seeded["url"])).hostname or "")
    shown = dict(seeded)
    if not all(_loopback(host) for host in hosts):
        shown.update(address="<address>", url="http://<address>:8080")
    if "image" in seeded:
        shown["image"] = public_image(str(seeded["image"]))
    return seeded if shown == seeded else shown


def marker(version: str) -> str:
    """The line that marks a comment as this candidate's guide."""
    return f"<!-- op-mcp-rc-guide {_parts(version)[0]} -->"


def bundle_version(version: str) -> str:
    """The extension's version, as its manifest writes it (semver)."""
    m = _parts(version)
    return f"{m[1]}.{m[2]}.{m[3]}-rc.{m[4]}"


def identifier(version: str) -> str:
    """The test project's identifier: client-check-2-1-0rc1."""
    return "client-check-" + _parts(version)[0].replace(".", "-")


def variant_for(
    version: str, previous: str | None, unchanged: bool | None
) -> tuple[str, str]:
    """The guide's variant and the sentence that says why."""
    m = _parts(version)
    final = f"{m[1]}.{m[2]}.{m[3]}"
    if previous and m[3] != "0" and unchanged:
        return "short", (
            f"**The short plan.** {final} is a patch release, and the Claude "
            f"Desktop extension and **the skill** are unchanged since "
            f"{previous} (only their version lines differ). So the person's "
            "part is the extension update, one list prompt, and the checks of "
            "what changed. The maintainers may still ask for the full guide: "
            f"`release_candidate.py guide {version} --variant full --post`."
        )
    if not previous:
        why = "no earlier release was found"
    elif m[3] == "0":
        why = f"{final} is not a patch release"
    elif unchanged is None:
        why = f"it couldn't be checked whether they changed since {previous}"
    else:
        why = f"the extension or the skill changed since {previous}"
    return "full", f"**The full guide**, because {why}."


def unchanged(run: Run, previous_commit: str, base: str) -> bool | None:
    """Whether the extension and the skill are the same at base as at the
    previous release, but for their version lines; None if git can't say."""
    status, _, _ = run(
        [
            "git", "diff", "--quiet", "-I", VERSION_LINE, previous_commit, base,
            "--", *UNCHANGED_PATHS,
        ]
    )  # fmt: skip
    return {0: True, 1: False}.get(status)


def tool_count(readme: str) -> str:
    """The number of tools the README names, else a phrase."""
    match = re.search(r"gives Claude (\d+) tools", readme)
    return match[1] if match else "as many as Claude's automated test counted"


_FLOOR = re.compile(r">=((?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))")


def desktop_floor(manifest: str) -> str:
    """The oldest Claude Desktop the extension installs on: the version in
    bundle/manifest.json's `compatibility.claude_desktop`, which must be a
    single `>=X.Y.Z` (#462)."""
    try:
        found = json.loads(manifest)["compatibility"]["claude_desktop"]
    except ValueError, KeyError, TypeError:
        found = None
    match = _FLOOR.fullmatch(found) if isinstance(found, str) else None
    if not match:
        raise GuideError(
            f"bundle/manifest.json's compatibility.claude_desktop is {found!r}, "
            "not a single >=X.Y.Z the guide can name."
        )
    return match[1]


def _around(floor: str) -> tuple[str, str]:
    """A Desktop version later than the floor and one older, for the guide's
    example of how to compare them."""
    major, minor, patch = (int(n) for n in floor.split("."))
    later = f"{major + 1}.0.0"
    if patch:
        older = f"{major}.{minor}.{patch - 1}"
    elif minor:
        older = f"{major}.{minor - 1}.0"
    else:
        older = f"{max(major - 1, 0)}.0.0"
    return later, older


def what_changed(folder: Path) -> str:
    """Part 4: the candidate's own file, or the stub that says it isn't
    written. The stub is copied there first, for whoever writes it."""
    path = folder / STUB
    if not path.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(_read(STUB), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


def plan_title(top: Path, version: str) -> str:
    """The test plan's title, from the issue template."""
    text = (top / PLAN_TEMPLATE).read_text(encoding="utf-8")
    match = re.search(r'^title: "?(.*?)"?$', text, re.M)
    if not match:
        raise GuideError(f"{PLAN_TEMPLATE} has no title.")
    return match[1].replace("{{version}}", version)


def values(
    *,
    version: str,
    previous: str | None,
    plan_url: str | None,
    python: str,
    tools: str,
    variant_reason: str,
    changed: str,
    seeded: dict[str, object] | None = None,
    variant: str = "full",
    desktop_floor: str,
) -> dict[str, str]:
    """Every value the templates name. Without `seeded` (the test
    OpenProject's numbers, from `test --only client-check`), placeholders
    stand where they go. `desktop_floor` is the manifest's (desktop_floor)."""
    m = _parts(version)
    desktop_later, desktop_older = _around(desktop_floor)
    plan_number = plan_url.rsplit("/", 1)[-1] if plan_url else ""
    seed = seeded or {}
    unseeded = {
        "address": "127.0.0.1" if variant == "short" else "<address>",
        "openproject_version": "<its version>",
        "project_id": "<project ID>",
        "target_project_id": "<target project ID>",
        "entry_id": "<entry ID>",
        "wp_id": "<WP ID>",
        "dana_id": "<Dana's user ID>",
        "eli_id": "<Eli's user ID>",
        "finn_id": "<Finn's user ID>",
    }
    filled = {key: str(seed.get(key) or default) for key, default in unseeded.items()}
    return {
        "version": m[0],
        "final": f"{m[1]}.{m[2]}.{m[3]}",
        "previous": previous or "the last release",
        "plan": f"#{plan_number}" if plan_number.isdigit() else "the test plan",
        "plan_url": plan_url or "the candidate's test-plan issue",
        "python": python,
        "tool_count": tools,
        "bundle_version": bundle_version(version),
        "desktop_floor": desktop_floor,
        "desktop_later": desktop_later,
        "desktop_older": desktop_older,
        "identifier": identifier(version),
        "variant_reason": variant_reason,
        "what_changed": changed,
        "password_file": f".release/{m[0]}/client-check-password",
        "values_note": (
            "Filled in by Claude from the test OpenProject. Use these numbers "
            "wherever the guide names them; the prompts below have them in "
            "place already."
            + (
                " A network address is never shown on GitHub: where the guide "
                "says `<address>`, type the Mac's address from step 1.1."
                if seeded and seeded.get("address") == "<address>"
                else ""
            )
            if seeded
            else "Claude fills these in at step 1.2 and posts this guide again "
            "with them. Use that copy: its prompts have the numbers in place."
        ),
        **filled,
    }


def _read(name: str) -> str:
    path = TEMPLATES / name
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise GuideError(
            f"The guide's template {path} can't be read: {error}"
        ) from None


def render(variant: str, filled: dict[str, str]) -> str:
    """The guide, every include and value in place."""
    if variant not in VARIANTS:
        raise GuideError(f"No guide variant {variant!r}: {', '.join(VARIANTS)}.")
    text = _INCLUDE.sub(lambda m: _read(m[1]), _read(f"{variant}.md"))
    if _INCLUDE.search(text):
        raise GuideError("An included template includes another: one level only.")
    # Twice: what_changed may name values itself.
    for _ in range(2):
        text = _VALUE.sub(lambda m: filled.get(m[1], m[0]), text)
    if left := sorted(set(_VALUE.findall(text))):
        raise GuideError(f"The guide names unknown values: {', '.join(left)}.")
    return text


def comments(text: str, version: str, heading: str) -> list[str]:
    """The guide as comment bodies, each under LIMIT, split before a
    "## Part" heading when it is too long for one."""
    pieces = re.split(r"(?m)^(?=## Part )", text)
    chunks: list[str] = []
    for piece in pieces:
        if chunks and len(chunks[-1]) + len(piece) <= LIMIT:
            chunks[-1] += piece
        else:
            chunks.append(piece)
    if any(len(chunk) > LIMIT for chunk in chunks):
        raise GuideError("A part of the guide is too long for one comment.")
    bodies = []
    for number, chunk in enumerate(chunks, 1):
        part = f" (part {number} of {len(chunks)})" if len(chunks) > 1 else ""
        bodies.append(
            f"{marker(version)}\n## {heading}{part}\n\n"
            f"<details><summary>Open the guide</summary>\n\n{chunk.rstrip()}\n\n"
            "</details>\n"
        )
    return bodies


def _require_plan(issue: str) -> None:
    if not ISSUE_URL.fullmatch(issue):
        raise GuideError(f"{issue!r} is not an issue of LS-Instruments/op-mcp.")


def posted(run: Run, issue: str, version: str) -> bool:
    """Whether the issue has a comment with this candidate's guide already."""
    _require_plan(issue)
    status, out, err = run(["gh", "issue", "view", issue, "--json", "comments"])
    if status:
        raise GuideError(f"Reading the plan's comments failed: {(err or out).strip()}")
    try:
        found = json.loads(out or "{}").get("comments") or []
    except ValueError, AttributeError:
        raise GuideError(f"Reading the plan's comments gave {out[:80]!r}") from None
    return any(
        marker(version) in str(c.get("body", "")) for c in found if isinstance(c, dict)
    )


def post(run: Run, issue: str, bodies: list[str], folder: Path) -> list[str]:
    """Posts each body as a comment on the issue; their URLs. Each body is
    written to folder/guide-N.md first, for gh to read."""
    _require_plan(issue)
    urls: list[str] = []
    for number, body in enumerate(bodies, 1):
        path = folder / f"guide-{number}.md"
        path.write_text(body, encoding="utf-8")
        status, out, err = run(
            ["gh", "issue", "comment", issue, "--body-file", str(path)]
        )
        if status:
            done = f" ({len(urls)} of {len(bodies)} posted)" if urls else ""
            raise GuideError(f"Posting the guide failed{done}: {(err or out).strip()}")
        urls.append(out.strip().splitlines()[-1] if out.strip() else issue)
    return urls


def _show(run: Run, commit: str, path: str) -> str:
    status, out, err = run(["git", "show", f"{commit}:{path}"])
    if status:
        raise GuideError(
            f"git show {commit[:12]}:{path} failed: {(err or out).strip()}"
        )
    return out


def build(
    run: Run,
    *,
    version: str,
    commit: str,
    previous: str | None,
    previous_commit: str | None,
    plan_url: str | None,
    folder: Path,
    seeded: dict[str, object] | None = None,
    variant: str | None = None,
) -> tuple[str, str, dict[str, str]]:
    """The guide for the candidate's version commit `commit`: its variant,
    its text and the values in it. The variant is the one the rule chooses
    (variant_for), unless one is given."""
    status, out, err = run(["git", "rev-parse", "--verify", "--quiet", f"{commit}^"])
    if status:
        raise GuideError(f"The version commit {commit[:12]} has no parent here.")
    base = out.strip()
    same = unchanged(run, previous_commit, base) if previous_commit else None
    chosen, reason = variant_for(version, previous, same)
    if variant and variant != chosen:
        reason = f"**The {variant} guide**, as asked for (the rule chooses the {chosen} one)."
        chosen = variant
    filled = values(
        version=version,
        previous=previous,
        plan_url=plan_url,
        python=_show(run, commit, ".python-version").strip(),
        tools=tool_count(_show(run, commit, "README.md")),
        variant_reason=reason,
        changed=what_changed(folder),
        seeded=seeded,
        variant=chosen,
        desktop_floor=desktop_floor(_show(run, commit, "bundle/manifest.json")),
    )
    return chosen, render(chosen, filled), filled


def heading(variant: str) -> str:
    kind = "the short plan" if variant == "short" else "the full guide"
    return f"The person's part: step-by-step guide ({kind})"
