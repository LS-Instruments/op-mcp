# Architecture decision records

An architecture decision record (ADR) states one decision that shapes op-mcp
for a long time: the context, the options, what was decided and why. It is
the reason behind a rule in [ENGINEERING.md](../../ENGINEERING.md), not a
plan. The plan is the GitHub issues and milestones (CONTRIBUTING.md,
"Before you start").

- **When a record is needed,** and how it is written and accepted:
  [CONTRIBUTING.md, "Architecture decisions"](../../CONTRIBUTING.md#architecture-decisions).
  Start from the [template](template.md).
- **One file per decision,** numbered in order: `NNNN-short-title.md`.
- **Status:**
  - *Proposed* while the decision is open;
  - *Accepted* when the maintainers decide (the decisions are written into
    the record);
  - *Rejected* when the maintainers decline it (the record stays, so the
    reasons aren't lost);
  - *Superseded by ADR NNNN* when a later record replaces it.

  A record isn't rewritten after it is accepted; a new record supersedes it.
- **Revisit:** every record names the month it is checked again, or the event
  that reopens it earlier. The six-monthly dependency review goes through the
  records whose date has come.

`tests/test_adr.py` checks the numbering, the header fields and this index.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-platform-baseline.md) | The platform baseline for op-mcp 2.x | Accepted |
