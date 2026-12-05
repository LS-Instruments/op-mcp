# Architecture decision records

An architecture decision record (ADR) states one decision that shapes op-mcp
for a long time: the context, the options, what was decided and why. It is
the reason behind a rule in [ENGINEERING.md](../../ENGINEERING.md), not a
plan. The plan is the GitHub issues and milestones (CONTRIBUTING.md,
"Before you start").

- **One file per decision,** numbered in order: `NNNN-short-title.md`.
- **Status:** *Proposed* while the decisions are open, *Accepted* when the
  maintainers decide (write the decisions into the record), *Superseded by
  ADR NNNN* when a later record replaces it. A record isn't rewritten after
  it is accepted; a new record supersedes it.
- **Every record starts from an issue,** like any other change.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-platform-baseline.md) | The platform baseline for op-mcp 2.x | Accepted |
