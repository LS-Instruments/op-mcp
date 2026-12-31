# How op-mcp is built: an agentic CI and release workflow

op-mcp is written and maintained largely by Claude Code agents. The
maintainers decide what gets built and what gets released, and the
repository's checks hold the agents' work to the same bar as anyone's. This
page shows the path a change takes from an issue to a release, and where a
person has to act. The rules themselves are in
[CONTRIBUTING.md](../CONTRIBUTING.md) and [ENGINEERING.md](../ENGINEERING.md).

```mermaid
flowchart TD
    A["Issue, in a milestone"] --> B["Implementation by an agent,<br/>in its own git worktree"]
    B --> C["Independent review by agents,<br/>each finding verified"]
    C --> D["Pull request: CI"]
    D --> E["Merge commit, empty body"]
    E --> F["release-please updates<br/>the release pull request"]
    F --> G["Release candidate:<br/>prepare (agent)"]
    G --> H["Client check<br/>(skill checks if the skill changed)"]
    H --> I{{"publish the candidate<br/>(maintainer)"}}
    I --> J{{"Merge the release pull request<br/>(maintainer)"}}
    J --> K["Release workflow: PyPI, GHCR,<br/>extension, GitHub release"]
    N["Nightly checks"] -.-> A
```

The two hexagons are the human gates. Everything else an agent may do.

## 1. Issues and milestones

Every change starts from an issue. There is no plan document: the issues,
the [milestones](https://github.com/LS-Instruments/op-mcp/milestones) and the
[op-mcp roadmap](https://github.com/orgs/LS-Instruments/projects/1) project
are the plan. Milestones are releases, chosen by
[semantic versioning](versioning.md), plus *Documentation (continuous)* for
docs and site work that ships on merge. Decisions that outlast a release
(a framework, a version cap, a support policy) start with an
[architecture decision record](adr/README.md) that the maintainers accept
before the work starts. Agents may draft one, but never decide it.

## 2. Implementation by agents

Claude Code agents write the changes, in practice each in its own git
worktree, on a branch named after its issue. The repository gives them what a new
contributor would need: [CLAUDE.md](../CLAUDE.md) with the rules for agents,
and `/add-tool` (`.claude/commands/add-tool.md`), the end-to-end recipe for
a new tool. The unit tests need no network and no OpenProject: an agent runs
ruff, mypy and the tests a change touches before each commit, and every
check before each push. Integration tests run against a disposable OpenProject container.

## 3. Review

Independent review comes before merging (ENGINEERING.md, "Engineering
practices" 4). It is a practice, not a check the repository enforces.
Reviewer agents read each pull request:

- a general code review, for bugs;
- the `mcp-reviewer` agent (`.claude/agents/mcp-reviewer.md`) for what a
  general review doesn't know: the layering, the error contract, tool
  annotations, version gating, the generated docs, the semver contract
  ([docs/versioning.md](versioning.md)) and the decision records.

Reviewers, human or AI, are sometimes wrong, so each finding is confirmed
against the code or a real server before anything changes for it
(ENGINEERING.md, "Engineering practices" 4). The depth fits the change: one
round for docs and changes that follow a pattern, as many as it takes for
code that releases, publishes or touches security (CLAUDE.md, "Reviewing").

## 4. CI

Every pull request runs:

- **lint and types:** ruff (rules and formatting) and mypy `--strict`;
- **unit tests** on the one supported Python, in both MCP protocol eras,
  failing below the coverage floor (`fail_under` in `pyproject.toml`), and
  on Windows;
- **the Docker image** and **the Claude Code plugin** checks;
- **integration tests** against every supported OpenProject (15–18), when
  the change touches the code or the dependencies;
- **the clean install** on Windows, macOS and Linux and **the newest
  dependencies**, when the dependencies or the supported Python change;
- **the audit**, when the dependencies, the Dockerfile or the workflows
  change.

The `main` ruleset requires these checks, so nothing merges until they pass.
Each night the integration tests, the parity check (the text and the JSON of
every tool's answer carry the same facts), the canaries (a dependency
release past a cap, a new MCP specification revision, a new OpenProject
release), the newest dependencies, the next Python, the clean install and
the audit run again, so a release of a dependency, of Python or of
OpenProject that breaks op-mcp shows before users meet it.

## 5. Merging

Pull requests merge with a merge commit and an empty body, never squashed
or rebased. Each commit keeps its
[Conventional Commits](https://www.conventionalcommits.org/) message, and
release-please reads each change once, so the changelog stays clean. The
commit types decide the next version.

## 6. Release candidates

Every release is tested as a release candidate `X.Y.ZrcN` first:

- an agent may run `scripts/release_candidate.py prepare`: the version
  commit, its unit tests, the `rc/` branch and the release workflow's dry
  run;
- the candidate is checked in real clients: the
  [client check](client-check.md) in Claude Desktop and Cowork, the
  [manual tests](manual-testing.md) and, when the skill changes, the
  [skill acceptance test](skill-acceptance.md) and the
  [agent evals](agent-evals.md);
- **only a maintainer runs `publish`**, which tags the candidate and
  publishes it for good.

## 7. Release

**Only a maintainer merges the release pull request**, by hand: a version
published to PyPI can't be withdrawn. The release workflow then:

- builds and checks the tag;
- publishes to PyPI by trusted publishing, with attestations;
- pushes the Docker image to GHCR, with a provenance attestation;
- builds, checks and attests the Claude Desktop extension;
- attaches the files to the GitHub release, moves the plugin's `release`
  branch, and only then makes the release public.

## What stays with people

The agents do the engineering. The maintainers decide the plan, accept the
decision records, publish release candidates and merge release pull
requests. Nothing reaches PyPI without a person.
