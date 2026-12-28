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
  Then only the old record's Status line, its Revisit line and its index row
  change. A new record may instead amend part of an accepted one, as ADR 0003
  and ADR 0004 amend ADR 0002. The accepted record's text still isn't
  rewritten: only its Status line gains a pointer, "Amended by ADR NNNN (the
  parts amended)", after its status and date, and the note under the index
  says which records amend which.
- **Revisit:** every record names the month it is checked again, and the
  event that would reopen it earlier. An accepted record links its revisit
  issue; the six-monthly horizon check (#263, CONTRIBUTING.md, "Horizon
  check") goes through those that are due.
- **An issue that needs a record** has the `needs-adr` label until the record
  is accepted.

`tests/test_adr.py` checks the numbering, the header fields and this index.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-platform-baseline.md) | The platform baseline for op-mcp 2.x | Accepted |
| [0002](0002-output-contract.md) | Output contract | Accepted |
| [0003](0003-output-schema-corrections.md) | Output-schema corrections | Accepted |
| [0004](0004-render-only-hidden-fields.md) | Render-only hidden fields | Accepted |
| [0005](0005-durations-outside-the-units-row.md) | Durations outside the Units row | Accepted |
| [0006](0006-text-and-structured-content-parity.md) | The text and the structured content carry the same facts | Accepted |
| [0007](0007-desktop-and-cowork-install.md) | How op-mcp installs in Claude Desktop and Cowork | Accepted |
| [0008](0008-parity-gaps-across-areas.md) | When the parity gaps of #277's areas are closed | Accepted |
| [0009](0009-hold-caio-below-1.md) | Hold caio below 1.0 | Accepted |

Amendments: [ADR 0002](0002-output-contract.md) is amended by
[ADR 0003](0003-output-schema-corrections.md) (D2),
[ADR 0004](0004-render-only-hidden-fields.md) (parts 1, 2 and 5),
[ADR 0005](0005-durations-outside-the-units-row.md) (part 5, Units) and
[ADR 0006](0006-text-and-structured-content-parity.md) (part 1, D1).
[ADR 0001](0001-platform-baseline.md) is amended by
[ADR 0007](0007-desktop-and-cowork-install.md) (decision 7) and
[ADR 0009](0009-hold-caio-below-1.md) (section 2, caio only).
[ADR 0006](0006-text-and-structured-content-parity.md) is amended by
[ADR 0008](0008-parity-gaps-across-areas.md) (Q7).
