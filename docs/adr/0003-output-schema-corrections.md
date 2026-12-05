# ADR 0003: Output-schema corrections

- **Status:** Accepted, 2026-12-06. The decision is in [Decision](#decision).
- **Issue:** [#324](https://github.com/LS-Instruments/op-mcp/issues/324)
- **Revisit:** 2027-07, with ADR 0002: [#317](https://github.com/LS-Instruments/op-mcp/issues/317). Revisit earlier if any of these happens:
  - the exception is used more than once in a review period;
  - a client turns out to depend on the narrower schema a correction widened.
- **Scope:** one case of the semver rule for output schemas: a published schema that a supported OpenProject version already violates. Everything else in [ADR 0002](0002-output-contract.md) stands.

## Context

[ADR 0002](0002-output-contract.md), D2 (a), makes the semver rule for output schemas structural: a change is compatible when every payload valid under the new schema is valid under the previous release's schema. By that rule, making a non-null field nullable is breaking (0002-output-contract.md:255-277, :260), and docs/versioning.md says so. From 2.0.0 on, every tool publishes such a schema.

**The gap.** A schema can promise more than one supported OpenProject version delivers: a field declared non-null that one major sends as `null`, for example. Under D2 (a), the only fix is a major release, for a change that alters no payload. This record decides that one case. It changes what docs/versioning.md covers, so it needs a record (CONTRIBUTING.md, "Architecture decisions").

**The facts,** from ADR 0002's evidence (mcp 2.3.0 and fastmcp 4.2.7, as locked at 71a2b1b) [V]:
- **The server never validates its results.** A `structuredContent` that doesn't match the schema goes out with only a pydantic serializer warning (0002-output-contract.md:86).
- **The mcp SDK client validates every result that isn't an error** against the listed schema, and raises `RuntimeError` ("Invalid structured content returned by tool …") when it doesn't conform (mcp/client/session.py:1101-1102, :1118-1154; 0002-output-contract.md:87).
- **So a schema that one OpenProject version violates already breaks the tool** for SDK clients on that version (0002-output-contract.md:88). Clients that don't validate already receive the value.
- **More often, nothing is sent at all.** Tools build a pydantic result model from OpenProject's response, so a `null` for a non-null field usually makes the model fail to build, and the call returns an error ("Internal error" once #275 lands; 0002-output-contract.md:94, :346, :433) [I]. docs/versioning.md lists turning an error into a success as breaking.
- **Prevention comes first.** ADR 0002 part 6 maps the recorded 15–18 fixtures and validates the dumps against the published schemas (0002-output-contract.md:236). Results through the test `Client` fixture are validated by the SDK too (:237). Most such slips should be caught before a release [I].
- **The compatibility check** (#321) compares each tool's schema snapshot with the last release tag's and fails a breaking change not marked `!` (0002-output-contract.md:239).

From these [I]: widening the schema to accept what that OpenProject version sends changes no payload that a client could have succeeded with. In both cases a client that failed on that version starts to succeed; nobody who succeeded starts to fail.

## Options

- **(a) Keep it breaking.** Every such correction waits for, or forces, a major release.
  - Semver: a major per slip, for a change no client can observe as a regression.
  - Cost: a release pull request, migration notes, plugin and image tags, and attention from everyone who pins `<N+1`, each time. Majors would stop meaning "your integration may break".
  - Risk [I]: it rewards declaring every field nullable up front, to avoid the risk, which makes the schemas less useful to agents.
  - The tool stays broken for validating clients on that version until the major ships.
- **(b) A patch-level fix under conditions** that keep the exception narrow and visible (the four in [Decision](#decision)).
  - Semver: patch (`fix(<area>)`).
  - Cost: one reviewed exception file read by #321's check, and a paragraph in docs/versioning.md.
  - Risk [I]: the exception grows into a loophole. The conditions answer that: evidence of a response outside the schema, only a widening, nothing else in the change, and an entry a reviewer approves.

No option adopts, replaces or drops a technology. Both rely on the mcp SDK's client-side validation as ADR 0002 evaluated it.

## Recommendation

(b). It fixes the tool for the clients it breaks without a major, keeps majors meaningful, and doesn't push authors to weaken schemas in advance. The four conditions keep it rare and reviewed, and ADR 0002's fixture validation still catches most cases before a release.

## Decision

Taken by the maintainers on 2026-12-06 (#324): **(b), as recommended.** A schema correction that meets all four conditions is a patch-level fix. The same day, after the fact-check pointed out that the result model usually fails to build instead, the maintainers extended condition 1 to that case (recommended):

1. **The evidence.** On a supported OpenProject version, OpenProject's response provably violated the schema: op-mcp either sent the value outside the schema, or failed the call with "Internal error" because the result model couldn't hold it. The evidence is a recorded fixture or an integration failure, linked in the issue. In the second case, the call that failed now succeeds; this exception covers that too, although docs/versioning.md otherwise lists turning an error into a success as breaking.
2. **Only a widening.** The fix only widens what the schema accepts for that field, for example by making it nullable. No rename, no new meaning, and nothing else in the same change.
3. **The commit.** It is committed as `fix(<area>)`, and the CHANGELOG entry names the tool, the field and the OpenProject version.
4. **The check.** The schema-compatibility check (#321) still flags it. It passes only through an entry in a reviewed exception file in the repository, in the style of `.github/accepted-advisories.toml`.

Anything outside these conditions stays breaking, including a field that "should have been nullable" when no supported OpenProject version ever sent `null`.

This amends ADR 0002, D2, for this one case only. ADR 0002 otherwise stands, and is not rewritten (docs/adr/README.md).

## Consequences

- **Work:**
  - docs/versioning.md gets a *Schema corrections* paragraph after *Output schemas*, with the four conditions and a link to this record (#324).
  - #321's check reads an exception file, proposed as `.github/schema-corrections.toml`, in its pull request or a follow-up. The name and format are #321's to settle. Proposed:
    - each entry names the tool, the field path in the schema, the OpenProject version that sent the value, and the issue with the evidence;
    - the check lets that one widening pass without `!`, and still fails any other breaking change;
    - an entry is stale, and fails the check, once the baseline release already contains the widened schema; it is removed then.
- **What stays breaking:**
  - anything beyond widening one field: a rename, a type or meaning change, a narrowing, or a widening bundled with other schema changes;
  - a widening with no supported OpenProject version shown to send the value;
  - turning any other error into a success: only an error caused by the schema being too narrow for a supported OpenProject version is covered.
- **Semver:** a correction under this record is a patch. Every other change to a published schema is judged by ADR 0002, D2.
- **Version caps:** none set or changed.
- **Signals that this is wrong before the revisit:**
  - the exception file gets more than one entry in a review period, which would mean the fixture validation misses what it should catch;
  - a client reports that a correction broke it, for example one that generated types from the narrower schema.
