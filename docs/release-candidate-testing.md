# Testing a release candidate

Every release is published first as a release candidate, `X.Y.ZrcN`, and
tested by hand before its release pull request is merged
([CONTRIBUTING.md, "Release candidates"](../CONTRIBUTING.md#release-candidates),
step 4). This page says what that test covers, in which order, and where the
results go. The documents it links say how to run each part.

## The tracking issue

Each candidate gets one tracking issue, made from the template
[`.github/ISSUE_TEMPLATE/release-candidate-test-plan.md`](../.github/ISSUE_TEMPLATE/release-candidate-test-plan.md).
It is the plan as a checklist, and the record: each run is linked from a
comment and ticked.

- `scripts/release_candidate.py prepare X.Y.ZrcN` opens it once the
  candidate is pushed, in the release's milestone and on the roadmap
  project at Todo, and names it in its closing summary. Run again for the same
  candidate, it reuses the issue. When it can't open the issue, it says what
  is left to do, with the `gh issue create` command once the body is
  written.
- The next candidate (`rcN+1`) gets its own issue, which links the previous
  one: it re-runs what the fix touches, plus sections 1 and 2.
- By hand: *New issue* → *Release candidate test plan*, then replace
  `{{version}}` (`X.Y.ZrcN`), `{{final}}` (`X.Y.Z`), `{{previous}}` (the last
  release) and `{{previous_plan}}` (a link to the previous candidate's plan,
  or nothing).
- Link the issue from the release pull request.

## Filling in the plan

The template is the same for every release. Two parts come from the release
itself:

- **"New in X.Y.Z"** (Scope): the release pull request's features, and
  anything installed or run in a new way.
- **Section 6, the upgrade:** one item per breaking change in the release
  pull request's notes. A minor or patch release usually has none, and the
  section keeps only its first two items.

Replace the italic placeholders with these items, or strike them through
when the release has none: a placeholder is never ticked. Section 4 runs the
agent evals only when the release changes the skill or a tool it calls.

## The order

1. **Automated evidence** (section 1): CI, the dry run and `publish`, then
   the published artefacts. Nothing manual starts before the candidate is
   published.
2. **The tools by hand** (section 2,
   [manual-testing.md](manual-testing.md)) against the harness container.
3. **The client check** (section 3, [client-check.md](client-check.md)):
   macOS, then Windows 11. On Windows, run F before installing uv, then C, D
   and H. Use a second OpenProject container for it, never the harness's.
4. **The skill** (section 4, [skill-acceptance.md](skill-acceptance.md) and
   [agent-evals.md](agent-evals.md)).
5. **Install surfaces and the upgrade** (sections 5 and 6).

The runs E and F need a machine without a uv of its own. If none is
available, strike them through and say so, as the 2.0.0rc2 plan did (#514).

## Sign-off

- Every box is ticked, or struck through with its reason.
- Every failure has its own issue. It blocks the release if it is a
  regression from the last release, leaks a secret or data, or breaks an
  install path; anything else goes to a later milestone.
- A blocker means a fix on `main` and a new candidate, with its own issue.
- With no open blocker, a maintainer merges the release pull request
  ([CONTRIBUTING.md, "Releasing"](../CONTRIBUTING.md#releasing), step 5).

## What isn't covered here

The four supported OpenProject majors are the integration matrix's job, not
the manual test's, and the agent evals and the integration tests cover
what can be automated. The scripts behind the client check also need to run on
Windows (#507).
