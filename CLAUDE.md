# CLAUDE.md

Rules for Claude Code sessions, and the agents they start, working in this
repository. They add to [CONTRIBUTING.md](CONTRIBUTING.md) and never override
it: read CONTRIBUTING.md first (workflow, checks, tests, compatibility,
releasing), then [ENGINEERING.md](ENGINEERING.md) (architecture, principles,
engineering practices, quality bar), [docs/versioning.md](docs/versioning.md)
(the semver contract). The plan is the GitHub issues, release milestones and
project, not a document (CONTRIBUTING.md, "Before you start").

## Where to push

- The project is **LS-Instruments/op-mcp**. Some clones still have the
  original upstream, `AndyEverything/openproject-mcp-server`, as their
  `origin`. That project is unmaintained: never push to it or open pull
  requests or issues there.
- Check `git remote -v`, push to the remote whose URL is
  `github.com/LS-Instruments/op-mcp`, and pass `-R LS-Instruments/op-mcp` to
  every `gh` command.

## Tracking work

- Every change starts from an issue (CONTRIBUTING.md, "Before you start").
- **Keep the issue's Status current** in the *op-mcp roadmap* project
  (organisation project 1):
  - **Todo** when the issue is filed (add it to the project at the same
    time);
  - **In Progress** as soon as work starts, not only when the pull request
    opens;
  - back to **Todo** if the work is parked;
  - closing the issue sets **Done**: check it did.
  - Do this for work done by agents too.

  ```bash
  gh project item-add 1 --owner LS-Instruments --url <issue URL>      # prints the item
  gh project item-list 1 --owner LS-Instruments --format json          # find an item's id
  gh project item-edit --project-id PVT_kwDOAhi8X84BuQXx --id <item id> \
    --field-id PVTSSF_lADOAhi8X84BuQXxzhsVuek --single-select-option-id <option>
  # options: Todo f75ad846, In Progress 47fc9ee4, Done 98236657
  ```

- **Mirror it into the issue's own status**, the one GitHub shows on the
  issue page. It isn't synced with the project: project Todo → issue
  **Todo**, In Progress → **In progress** (**In review** while its pull
  request is open), Done comes with closing. Never set Done, Not planned or
  Duplicate on an open issue: that closes it.

  ```bash
  gh issue view <N> -R LS-Instruments/op-mcp --json id -q .id          # the issue's node id
  gh api graphql -f query='mutation($i:ID!,$s:ID!){setIssueStatus(input:{issueId:$i,statusId:$s}){issue{number}}}' \
    -f i=<issue node id> -f s=<status>
  # statuses: Todo IS_kgAD, In progress IS_kgAE, In review IS_kgAI
  # (all: repository.planningStatuses in the GraphQL API)
  ```

- Keep `Closes #N` in pull request descriptions, never in commit messages:
  release-please copies it into the release pull request, and the project's
  "Pull request linked to issue" workflow then moves the closed issue back
  to In Progress. After a release, check its issues are still Done.

## Working through a milestone

- This is the work of the team that develops op-mcp. Do it only when a
  maintainer asks you to take on a milestone; for a contributor from outside
  the team, help with their own issue or pull request instead.
- When you do, work through the milestone as CONTRIBUTING.md says ("Working
  through a release milestone"): groom it, close every decision, run the
  live checks, plan the order, then build and release it. Don't start its
  work before the first three steps are done (#579). Run the live checks
  as "Tests" below says: one OpenProject container locally, the other
  majors on CI.
- **Ask the decisions in one batch,** with the question tool where the client
  has one, following "Asking and reporting". Record each answer on its issue.
- **Then work end to end:**
  - take the recommended option for anything still small, and record it on
    the issue;
  - merge pull requests once they are reviewed ("Reviewing") and green;
  - ask again only about something that changes the plan a lot.

  The limits in "Merging and releasing" and "Architecture decisions" still
  hold.

## Merging and releasing

- Merge pull requests with a merge commit and an **empty body**:
  `gh pr merge N --merge --body ""` (CONTRIBUTING.md, Workflow rule 7). Never
  squash, rebase or force-push a shared branch.
- **Never merge a release pull request** (`chore: release X.Y.Z`): a
  maintainer merges it by hand, because publishing to PyPI can't be undone.
  Prepare and check it, then hand it over; afterwards check PyPI, GHCR, the
  GitHub release, that the site shows the new version
  (`curl -s https://ls-instruments.github.io/op-mcp/ | grep -o 'Release <strong>[^<]*'`)
  and that no release candidate's draft is left
  (`gh api repos/LS-Instruments/op-mcp/releases --paginate -q '[.[] | select(.draft and (.tag_name | test("rc[0-9]+$")))] | .[].tag_name'`
  prints nothing): CONTRIBUTING.md, "Releasing", step 9. **Never delete a
  final release's draft:** one whose extension jobs failed after PyPI stays
  a draft for good (#203), and that is expected.
- **Release candidates:** you may run
  `scripts/release_candidate.py prepare X.Y.ZrcN` (the version commit, its
  tests, the `rc/` branch and its dry run), **never `publish`**: it tags and
  publishes for good, and only a maintainer runs it (CONTRIBUTING.md,
  "Release candidates"). Run `prepare` in the checkout the maintainer will
  publish from: `publish` reads the state `prepare` writes there.
- **Testing a candidate** (#566), every candidate, for every contributor:
  once it is published, run `scripts/release_candidate.py test X.Y.ZrcN
  --post` (the machine part; it posts its report on the test plan), and
  make sure the step-by-step guide to the person's part is on the plan
  (`prepare` posts it). Before the person starts, write the guide's
  Part 4, the checks of what changed, and offer to guide them through the
  test, step by step; set up and remove the test OpenProject when they ask
  (docs/release-candidate-testing.md, #629). The person tests end to end on
  Windows; other platforms get a smoke test. While guiding, check what a
  step changed through OpenProject's API, never through op-mcp (#631).

## Python

op-mcp supports **exactly one Python version**, named in `.python-version`
([ENGINEERING.md](ENGINEERING.md#python) says why). Don't add versions to CI
or to the docs. Every `uvx` / `uv tool` example pins it with
`--python`, because uv chooses its interpreter before it reads
`requires-python`.

## Architecture decisions

- A change that needs an architecture decision record (CONTRIBUTING.md,
  "Architecture decisions") doesn't start without an *Accepted* one. Don't
  start an issue labelled `needs-adr`. When a task turns out to need a record,
  stop and say so; offer to draft it. Carrying out a decision of an accepted
  record needs no new one.
- Draft records with status *Proposed*, from `docs/adr/template.md`. Evaluate
  every technology an option adopts, or keeps and depends on, from primary
  sources: the version in use, the latest release, the declared range, its
  support horizon, the alternatives. Check
  the facts with an independent reviewer before handing the record over.
- **Never decide for the maintainers.** Don't write the *Decision* section,
  set *Accepted* or *Rejected*, or merge the record until the maintainers have
  given each decision; ask for them, then record them as given.

## Asking and reporting

These hold for every contributor Claude asks or reports to, not only the
maintainers, in chat and in issue and pull request comments (#565, decided by
the maintainers on 2026-12-12).

- **Asking for a decision:** assume the reader knows the code less well than
  you do.
  - Say the problem in plain words, with a tiny concrete example.
  - For each option, say what it means in practice: what changes for users,
    what it delays.
  - Give a recommendation, and ask for a short reply ("reply A or B").
  - No file paths, record numbers or jargon unless the reader asks for them.
- **Reporting progress:** as CONTRIBUTING.md's "Reporting progress" says
  (for every contributor, #593): what is done and what was checked; what is
  still running and how that shows; a rough time to finish, worked out again
  from what is left; what happens next and what the reader can do then. In a
  long piece of work, give the time for each item and for the whole goal,
  even when nothing moved ("no change"); for several items, add the block
  with a progress bar per item and a line for the whole goal. Also say that
  Claude is watching it and will report when it ends, and have agents report
  the same way.

## Adding tools

- To add a tool or an OpenProject resource, follow `/add-tool`
  (`.claude/commands/add-tool.md`): it is the end-to-end recipe, from the
  endpoint check on every supported major to the regenerated docs and the
  commit type.

## Documentation and the site

- **Write for one reader:** a Claude Desktop user who wants to do agentic
  project management, not necessarily technical (decided by the
  maintainers, #531 and #523). That covers the README's opening, the site
  (`landing/`) and the plugin listing.
  - Claude Desktop comes first, in plain words.
  - Name the two parts **the connector** (op-mcp, the extension or MCP
    server) and **the skill**. On the site, every mention of them is bold.
- **Keep it complete for everyone else.** Claude Code users, administrators
  and developers still find everything they need. Get there through
  structure, not by cutting:
  - the plain opening and the quick start first;
  - the technical detail further down, or in `docs/`, linked from the
    opening.
- **Tell users of every feature in its own pull request** (#699): the README
  and the site, in the words above. Site text for what isn't released yet
  goes between `{{#with <tool>}}`, or `{{#with X.Y.Z}}` when it is no new tool,
  and `{{/with}}` (CONTRIBUTING.md, "Checks
  to run locally", the landing page).

## Reviewing

- Review changes to tools, gateways, services, the dependencies, the
  Dockerfile, `.python-version`, the release workflow or configuration, or
  `docs/versioning.md` with the `mcp-reviewer` agent (`.claude/agents/mcp-reviewer.md`) for the contract
  and consistency checks a general code review doesn't know: layering, the
  error contract, annotations, version gating, generated docs, semver,
  architecture decision records. Verify each finding
  before acting on it (ENGINEERING.md, "Engineering practices" 4).
- How reviews run (#447, decided by the maintainers on 2026-12-11):
  - A review of a diff that touches anything the bullet above lists
    includes the `mcp-reviewer` lens, and gives it the commit log as well as
    the diff.
  - Its "Checked and passed" list and its semver verdict are reports, not
    findings: keep them, but don't send them for verification.
  - Depth by kind of change. A mechanical or pattern-following change, or
    docs: one full round, then a narrow check before merging. Code that
    releases or publishes, and security-sensitive code: full depth, a
    security and safety lens, and as many rounds as it takes. Other changes:
    as before.
  - A finding gets a second verifier only when the first says it is real; it
    stands only if both do. A verifier reproduces a finding with the tests
    that cover it, not the full suite.
- `tests/test_docs_links.py` fails if an agent or command named here is
  renamed or deleted: update this file in the same change.

## Tests

- The unit tests need no network. Before each commit, run ruff, mypy and
  the tests the change touches; before each push, every check in
  CONTRIBUTING.md ("Checks to run locally"), in both MCP eras (#447). For a
  change to docs and the site only, run `uv run pytest --docs-only` instead
  of the full suite, and leave the rest to CI (#542).
- `.claude/settings.json` denies Claude's file tools access to `.env`, and
  its hook formats each edited Python file with ruff and reports what
  `ruff check` still finds. It needs uv; it doesn't replace the checks.
- An OpenProject container needs about 2–3 GB of memory. When Docker has
  little, keep **one** container and share it:
  - run `OPENPROJECT_DOCKER=1 OPENPROJECT_DOCKER_KEEP=1 uv run pytest -m integration …`;
  - each test session gets its own scratch project;
  - a session deletes its projects one at a time, but not in step with the
    other sessions: a 403 `MissingPermission` in your scratch project can
    come from another session's cleanup archiving it (#334);
  - leave the other OpenProject versions to CI;
  - never stop or remove a kept container another session may be using.

## Public repository

Never put internal details of any organisation that uses op-mcp into code,
tests, fixtures, commits, issues or pull requests. That includes instance
URLs, IDs, project or people's names, and credentials.
