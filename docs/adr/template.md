# ADR NNNN: Title in a few words

<!--
Copy this file to docs/adr/NNNN-short-title.md (the next free number), fill
it in, and add a row to the index in docs/adr/README.md. Delete these
comments. CONTRIBUTING.md, "Architecture decisions", says when a record is
needed and how it is accepted.
-->

- **Status:** Proposed, YYYY-MM-DD.
- **Issue:** [#N](https://github.com/LS-Instruments/op-mcp/issues/N)
- **Revisit:** YYYY-MM, or earlier if _the event that would reopen it_. Once accepted: [#N](https://github.com/LS-Instruments/op-mcp/issues/N).

## Context

What forces a decision now, and what is in scope. State the facts with their
sources (a URL, or `file:line` at a named commit), and mark inferences and
estimates as such.

## Options

Each option considered, including keeping things as they are, with its cost,
risks and semver impact under [docs/versioning.md](../versioning.md).

When an option adopts a technology, or keeps one it depends on (a framework,
a library, a protocol revision, a runtime, a base image, a service), evaluate
it:

| Component | Version today | Latest | Declared range | Support horizon / end of life | Alternatives |
|---|---|---|---|---|---|
| | | | | (source) | |

## Recommendation

The option the author recommends, and why.

## Decision

Empty while the status is Proposed. The maintainers write what they decided,
and say where it differs from the recommendation.

## Consequences

What follows from the decision: the work it creates (as issues), what it
rules out, and the semver impact. The version caps it sets or keeps, each
with the issue that reviews it and its review date. The signal that would
show the decision is wrong before the revisit date.
