# Engineering

How op-mcp is built, and why. This file holds the rules that outlast any one
plan:

- [CONTRIBUTING.md](CONTRIBUTING.md) is the how-to: workflow, checks, tests,
  releasing.
- [docs/versioning.md](docs/versioning.md) is the compatibility contract:
  supported OpenProject versions and semantic versioning of the tool
  interface.
- [docs/adr/](docs/adr/README.md) holds the architecture decision records:
  why the platform is built on what it is built on, and the options that were
  weighed.
- The plan (what comes next, and in which release) is on GitHub: the
  [release milestones](https://github.com/LS-Instruments/op-mcp/milestones) and the
  [op-mcp roadmap](https://github.com/orgs/LS-Instruments/projects/1) project. CONTRIBUTING.md
  says [how issues are filed](CONTRIBUTING.md#before-you-start).

## Purpose

op-mcp exposes the OpenProject API v3 to MCP clients. It aims to be a small,
modern, fully typed and well-tested Python service that:

- installs in one line (`uvx op-mcp`, or the published Docker image), or
  from one file in Claude Desktop (the `op-mcp.mcpb` extension, ADR 0007);
- works the same on every supported OpenProject version;
- tells its caller what OpenProject actually did, so an agent can act on it
  without guessing;
- is guarded by CI, with references generated from the code so they can't
  drift.

## Architecture

The code is layered. A tool call passes through these layers in order, from
the network to the answer the caller reads:

1. **Transport:** one pooled HTTP session per OpenProject credentials, from
   a client factory, with authentication, retries, and HTTP errors mapped to
   typed exceptions in one place.
2. **Typed API gateways:** one per OpenProject area, returning typed
   responses (OpenProject's HAL shapes).
3. **Services:** the domain logic (filters, payloads, links) as pure
   functions, testable without a server.
4. **Mappers:** pure functions from the gateways' typed responses to result
   models.
5. **Thin tool adapters:** the MCP tools validate their input, call the
   services, gateways and mappers, and return a result model.
6. **Presentation:** one renderer per result model, writing the answer as
   Markdown text for people and agents.

The **result models** are the output contract
([ADR 0002](docs/adr/0002-output-contract.md)): what each tool returns, in
op-mcp's own names, never OpenProject's HAL. A tool sends its result model
twice: as JSON in `structuredContent`, described by the output schema
inferred from the model, and as the Markdown that presentation renders from
it. The text holds no fact the JSON lacks, except as
[ADR 0004](docs/adr/0004-render-only-hidden-fields.md) allows, because some
clients give the model only the JSON. ADR 0004's hidden fields
(`Field(exclude=True)`), which the schema and `structuredContent` leave out
and only presentation reads, hold only presentation flags, and values
OpenProject sent or the call gave in the form the text prints them, when the
JSON or the call's own arguments carry the same fact, save the one exception
ADR 0004 names (a program's or portfolio's kind, which `get_project` gives).

The two forms carry the **same facts**
([ADR 0006](docs/adr/0006-text-and-structured-content-parity.md)), because
each reaches an agent alone: Claude Code gives its model only the JSON,
Claude Desktop only the text. So the rule also runs the other way: every
fact the JSON carries is readable in the text, IDs of references included,
except what an exemption of ADR 0006's four kinds allows (ADR 0004's forms,
a value a list abridges and says so, a notice's code and field, the
workspace kind), each with its reason. A value the call gave is printed from
the published field, not echoed. Descriptions, the server instructions and
the skill point at neither form alone. The parity check
(`tests/test_parity.py`) holds both directions on the recorded responses and
the samples; what it can't see, whether a fact reads right, is for review.

Who calls whom:

- The tool adapters drive the work: they call the gateways, services and
  mappers. The registration helper, not the adapter, hands what the adapter
  returns to presentation and sends the result, so a failure while rendering
  is reported like any other.
- Transport knows nothing of the gateways, and the gateways, services,
  mappers and presentation know nothing of the tools.
- The result models import nothing else from op-mcp, so a diff in them is a
  change to the contract, unless it touches only hidden fields. A published
  schema can also change when a tool returns another model, or when a fastmcp
  or pydantic upgrade generates it differently; the `tools/list` snapshot
  (`tests/snapshots/tools_list.json`) shows every such change. The mappers
  import only the result models, the typed responses and the compat module;
  presentation imports only the result models (`tests/test_layers.py`).

Until every area has moved to result models (#277), some tools still build
their Markdown themselves and return it as text, with no output schema.

Everything that differs between OpenProject versions lives in one compat
module. Which file holds which layer is in CONTRIBUTING.md,
[Code layout](CONTRIBUTING.md#code-layout).

The server is **safe by construction**:

- settings are typed and validated at start-up, and the API key is a secret
  that never appears in logs or error messages. Every setting is a field of
  the one settings model (`settings.py`), read once at start-up and passed
  down; nothing else reads the environment;
- the network transport (HTTP) refuses to start without authentication
  unless it is switched off explicitly;
- errors are typed: a tool that fails raises an MCP error whose message starts
  with a fixed category, never a success that says "error";
- no lost updates: a write sends the lock version it read, and a conflict
  re-reads instead of overwriting someone else's change.

## Principles

1. **Safety net before change.** Restructure code only behind tests that pin
   its current behaviour, including the integration tests on every supported
   OpenProject version.
2. **Automate the drift away.** Keep one source of truth for each fact (the
   version, the tool list, the supported range) and generate the rest from it.
   Don't keep a hand-maintained copy of something the code can produce.
3. **Small, independent changes.** One change per pull request; API expansion
   adds one OpenProject resource per pull request, unit-tested and verified on
   a real server.
4. **This repository is the trunk.** op-mcp is maintained independently of the
   project it was forked from; changes are made here, not sent upstream.
5. **Verify feasibility before promising.** Check that the API offers
   something, on every supported version, before committing to build it. Some
   things that look possible are not in the API at all (wiki page content,
   story points).
6. **Compatibility is designed in, not bolted on.** Every API change states the
   oldest OpenProject version it needs and is tested on all supported versions
   ([docs/versioning.md](docs/versioning.md)).

## Engineering practices

1. **Check OpenProject's behaviour on a real instance, then lock it in with an
   integration test on every supported version, before relying on it.**
   OpenProject's documentation and its behaviour differ, and its behaviour
   changes between versions: OpenProject 15 and later send a null progress
   for a work package nobody has set progress on, and only 16 and later filter
   time entries by the polymorphic `entity_type`/`entity_id`.
2. **Every user-visible bug gets a test that fails without the fix.** A test
   that passes before the fix proves nothing; one that fails first shows it
   catches the bug and keeps it fixed.
3. **Anything stated in two places gets a test that catches drift.** Copies
   drift silently: the hand-written tool catalog once listed 40 tools when
   there were 71. So a test compares each copy with its source: the tool
   reference and the compatibility table with the code, the supported
   OpenProject range with the CI matrix, the README's pinned release with the
   package version, and the links in the main documents with their targets.
4. **Independent review before merging, and each finding verified before
   acting on it.** A review checks correctness and the contract (does the
   change break the tool interface as defined in
   [docs/versioning.md](docs/versioning.md)?). Reviewers, human or AI, are
   sometimes wrong: confirm a finding against the code or a real server before
   changing anything for it.
5. **End-to-end test in Claude Desktop and Claude Code on the release candidate
   before the release pull request is merged.** Unit and integration tests
   check the server; only a real client shows how a model reads the tool
   descriptions and the answers, and that is where the remaining problems
   show up.
6. **OpenProject facts go into the server's output, tool descriptions and
   instructions; working method goes into the skill.** Every MCP client sees
   the tool descriptions, the server instructions and the answers, but not
   every client loads a skill. How OpenProject behaves (when progress is
   read-only, what a relation reschedules) belongs with the tool, or in the
   instructions when it spans several tools; how to plan and run a project
   with it belongs in the skill.
7. **Answers say what OpenProject did on its own.** The caller sees only the
   answer. When OpenProject reschedules successors or parents after a date
   change (automatic scheduling), the answer lists the work packages it moved,
   so the caller doesn't have to find out later.
8. **Few requests, and live data stays live.** Cache only reference data that
   rarely changes (statuses, types, priorities, the API spec); work packages,
   time entries and memberships are always read fresh, because an agent acts
   on what it reads. Filter on the server (the filters built in `services/`)
   rather than fetching everything and filtering in Python, and avoid N+1
   requests: one request per element of a list the API could embed or filter.
9. **Decisions that outlast a release are recorded before the work starts.**
   Choosing or keeping a framework, a major dependency or a protocol revision,
   setting a version cap, changing a support policy, the architecture or the
   semver contract (the full list is in CONTRIBUTING.md, "Architecture
   decisions") starts with an architecture decision record
   ([docs/adr/](docs/adr/README.md)) that weighs the options and evaluates
   every technology it adopts, or keeps and depends on: its current version,
   support horizon and alternatives. The maintainers accept it before the work
   starts, and it names when it is revisited. 1.0.0 shipped on an unsupported
   framework because no such evaluation was made
   ([ADR 0001](docs/adr/0001-platform-baseline.md)).
10. **Every six months, a horizon check: what is about to end or change
    around op-mcp.** Dependabot keeps the dependencies current inside their
    ranges, the audit blocks known vulnerabilities, and the nightly canaries
    report a release past a cap, a new MCP specification revision and a new
    OpenProject release (CONTRIBUTING.md, "Dependency updates and audits").
    None of them sees a supported line heading for its end of life while it
    still gets updates, or a decision whose time to be revisited has come:
    op-mcp still required fastmcp 2.x months after its support ended, and it
    was found by chance (#262). So each January and July the horizon check
    looks at:
    - the end-of-life dates of Python, Debian (the Docker base), Node,
      fastmcp, mcp and OpenProject;
    - the capped majors and their review dates;
    - the MCP specification's revisions and extensions;
    - op-mcp's positioning next to OpenProject's native MCP server;
    - the support window;
    - the architecture decision records whose revisit month has come;
    - the alerts dismissed in `.github/mcpb/README.md`: do the reasons still
      hold;
    - from 2.0.0 on, whether the vulnerability fixes were released within
      SECURITY.md's deadlines.

    Each move it finds becomes an issue, and a decision to reopen gets a
    record (9). An end of life within twelve months is a need: with a check
    every six months, each is seen with six months or more left to act. How:
    [CONTRIBUTING.md](CONTRIBUTING.md#horizon-check).

## Quality bar

A change is done when it keeps all of this true:

- **Code:**
  - `ruff` and `mypy --strict` are clean, and there is no bare `except`;
  - one pooled transport with a gateway per OpenProject area, typed settings
    and secrets, and a client that is injected from a factory keyed by
    credentials, not an import-time global;
  - a typed error taxonomy, including "feature not available on this
    version";
  - one input convention for tools: flat, annotated parameters;
  - version differences only in the compat module.
- **Tests:**
  - one pytest suite, with coverage measured against a floor that only goes
    up;
  - integration tests against a disposable OpenProject for every supported
    major version, and MCP end-to-end tests through an MCP client;
  - all of it green in CI before merging.
- **API coverage:** every tool has unit tests, records the oldest OpenProject
  version it needs, and passes on the version matrix; the generated
  [compatibility table](docs/compatibility.md) says what is covered and what is
  left out on purpose.
- **Distribution:**
  - `uvx op-mcp` and `pipx install op-mcp` work, with one CLI and a
    `--transport` option;
  - a multi-stage, non-root Docker image on GHCR;
  - a Claude Desktop extension, `op-mcp.mcpb` (ADR 0007): a `uv` MCP Bundle
    built from `bundle/` by `scripts/build_bundle.py`, with the release's
    pins, packed by the pinned mcpb CLI, attested, and started on Windows,
    macOS and Linux in CI;
  - releases built and published by CI from a tag (PyPI with trusted
    publishing, GHCR, and the files on the GitHub release), with one source
    for the version and a CHANGELOG entry;
  - the tool interface follows semantic versioning, and the release notes
    state the supported OpenProject range.
- **Documentation:**
  - LICENSE and NOTICE ship with the code;
  - the [tool reference](docs/tools.md) and the compatibility table are
    generated, never edited by hand;
  - contributors find the workflow in CONTRIBUTING.md and the reasons here;
  - no dead links.

## Python

op-mcp supports **exactly one Python version**, today 3.14 (decided in
#207). It is an application, and every way it ships brings its own Python:
`uvx --python …`, the Docker image, the bundle. Supporting several versions
would only help `pip` installs into an existing Python, which the docs don't
recommend. One version means one setup tested end to end that matches what
users run, a shorter CI run, and one number in the docs.

- **Which version:** the newest Python for which every dependency publishes
  wheels on Windows, macOS and Linux and the full CI passes.
- **When it moves:** about once a year, in its own minor release announced in
  the changelog, after the nightly *Next Python canary* (wheels on every
  platform and the unit tests, on the next version) has been green.
- **One source:** `.python-version` names it. CI, the Docker image, the
  README's examples, the package classifiers, `requires-python` and the ruff
  and mypy targets follow it, and
  `tests/test_python_version.py` fails when they drift. A nightly
  clean-install test installs the published release on fresh Windows, macOS
  and Linux machines, the way the README tells users to.
- Don't add Python versions to CI or to the docs.
- Every `uvx` or `uv tool` example pins the version with `--python`, because
  uv chooses its interpreter before it reads `requires-python`.
- `requires-python` is a floor at that version (`>=3.14`), with no upper
  bound (the bundle's private `pyproject.toml`, which isn't published, pins
  `>=3.14,<3.15` instead, ADR 0007): with one, `pip` on a newer Python would quietly install the last
  op-mcp that allowed it. On an older Python, an unpinned `pip install op-mcp`
  resolves to the last release that accepted it (1.0.2 for Pythons before
  3.14); only asking for a newer release by version fails, with a clear
  message.
- ruff and mypy check the code for that version (`target-version`,
  `python_version`), so the code may use everything it offers.

How to move to a new version is in
[CONTRIBUTING.md](CONTRIBUTING.md#supported-python).
