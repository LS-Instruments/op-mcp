---
name: Release candidate test plan
about: The test plan of one release candidate, ticked as it is run (docs/release-candidate-testing.md)
title: "test: release-candidate test plan for {{version}}"
labels: area:testing
---

The test plan for **op-mcp {{version}}**, run before the release pull request of {{final}} is merged. [docs/release-candidate-testing.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/release-candidate-testing.md) says how to use it. Each item links the document that says how to run it; this issue says what to run, in which order, and where each result goes.

{{previous_plan}}

## Scope

- **Under test:** {{version}} as published: PyPI `op-mcp=={{version}}`, `ghcr.io/ls-instruments/op-mcp:{{version}}`, and the assets of the [v{{version}} prerelease](https://github.com/LS-Instruments/op-mcp/releases/tag/v{{version}}) (`op-mcp.mcpb`, the skill zip, wheel, sdist).
- **Compared with:** {{previous}}, the release users have now.
- **OpenProject:** the supported majors are CI's job (the integration matrix). The manual tests use one test instance on the latest supported version, with fictional data only.
- **New in {{final}}, so tested for the first time:** _from the release pull request's notes: its features, and every breaking change (section 6)._

## Environment

- [ ] **Test instance for the tools:** the harness OpenProject container ([CONTRIBUTING.md, "Tests"](https://github.com/LS-Instruments/op-mcp/blob/main/CONTRIBUTING.md#tests)), with its scratch projects.
- [ ] **Instance for the client check:** a separate container, reachable from the Windows machine on the local network ([client-check.md, "OpenProject"](https://github.com/LS-Instruments/op-mcp/blob/main/docs/client-check.md#openproject)). Don't point a client at the harness container: test sessions archive and delete its projects.
- [ ] **Machines:** macOS, and Windows 11 with Claude Desktop installed both ways (EXE and MSIX). Note whether each has a uv of its own: runs E and F need a machine without one.
- [ ] **Client versions:** record Claude Desktop's version before each run ([client-check.md, "The client version"](https://github.com/LS-Instruments/op-mcp/blob/main/docs/client-check.md#the-client-version)).

## 1. Automated evidence

- [ ] CI on the release candidate's commit: unit tests, the integration matrix, docs and site checks.
- [ ] The Release workflow's dry run on `rc/{{version}}`, then `publish`.
- [ ] Publication checked: PyPI has {{version}} as a pre-release ({{previous}} stays the default for `pip` and `uvx` without `--pre`); GHCR has the `{{version}}` tag (`latest` stays {{previous}}); the GitHub release is a prerelease and not *Latest*; the `release` branch didn't move.

## 2. The tools, by hand ([manual-testing.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/manual-testing.md))

- [ ] §1–8 per area, the scenarios and the edge cases, against the harness container. Record pass, fail and skipped counts, with a link.
- [ ] §0, the Claude Desktop extension: install `op-mcp.mcpb` from the prerelease, the settings dialog, the key stored by the client, a first call.

## 3. The client check ([client-check.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/client-check.md))

The four prompts in each run, the [ADR 0007 checks](https://github.com/LS-Instruments/op-mcp/blob/main/docs/client-check.md#the-extensions-checks-from-adr-0007) for the extension runs, and [what counts as a failure](https://github.com/LS-Instruments/op-mcp/blob/main/docs/client-check.md#what-counts-as-a-failure). Runs A–D get all four prompts; E–H get the start-up checks and prompt 1 ([the runs](https://github.com/LS-Instruments/op-mcp/blob/main/docs/client-check.md#claude-desktop)).

macOS:

- [ ] A: extension, uv of your own, Chat
- [ ] B: extension, uv of your own, Cowork
- [ ] E: extension, no uv, Chat (uv out of the way, as client-check.md says)
- [ ] G: manual configuration, Chat and Cowork

Windows 11, in this order, because F needs a machine without uv:

- [ ] F: extension, **no uv** (before installing uv)
- [ ] install uv
- [ ] C: extension, Chat, on the EXE install **and** on the MSIX install
- [ ] D: extension, Cowork
- [ ] H: manual configuration, Chat and Cowork (record EXE or MSIX; also on MSIX if C failed only there)

A run that can't be done is struck through with the reason, as 2.0.0rc2's plan did (#514).

## 4. The skill ([skill-acceptance.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/skill-acceptance.md), [agent-evals.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/agent-evals.md))

Both are required when the release changes the skill or a tool it calls; otherwise the acceptance alone.

- [ ] Skill acceptance, steps 1–7, with the skill zip from the prerelease.
- [ ] Agent evals, with and without the skill, on a subscription login (agent-evals.md says how; no API key).

## 5. Install surfaces

Each from the README, as written, with the candidate's version in place of the pinned one:

- [ ] **PyPI with `uvx`:** `uvx --python 3.14 op-mcp=={{version}} --version`, then a `test_connection` from an MCP client.
- [ ] **The `op-mcp` command** (`uv tool install --python 3.14 op-mcp=={{version}}`): starts on stdio; `op-mcp --help` lists the options the README names.
- [ ] **Docker, HTTP:** the GHCR image with `MCP_API_KEYS` and `MCP_ALLOWED_HOSTS`; `docker ps` shows `healthy`; a client connects with its key. Then the refusals the README promises: no `MCP_API_KEYS`; `0.0.0.0` without `MCP_ALLOWED_HOSTS`; an unlisted `Host` (421); a foreign `Origin` (403); `GET /mcp` (405).
- [ ] **HTTP without Docker:** `op-mcp --transport http` listens on `127.0.0.1` by default.
- [ ] **Claude Code plugin and skill:** the README's marketplace follows the `release` branch, still {{previous}}, so add it at the tag (`LS-Instruments/op-mcp@v{{version}}`); the plugin installs, the skill loads, a tool call answers.
- [ ] **claude.ai** with the skill zip from the prerelease: upload, then one prompt that loads it.

## 6. Upgrade from {{previous}}

Start from a working {{previous}} set-up and change only the version. The release pull request's breaking changes, and the README's upgrade notes, are the reference: one item per breaking change.

- [ ] **stdio client** (Claude Desktop or Claude Code, manual configuration): change `op-mcp=={{previous}}` to `op-mcp=={{version}}`, restart; the same prompts answer.
- [ ] **Docker HTTP server** running {{previous}}: on {{version}} it starts with the same settings, or refuses with the line the notes describe.
- [ ] _one item per breaking change in the notes_

## Recording and sign-off

- Record each run where its document says ([client-check.md, "Recording the results"](https://github.com/LS-Instruments/op-mcp/blob/main/docs/client-check.md#recording-the-results), [skill-acceptance.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/skill-acceptance.md)); link it in a comment here and tick the box.
- A failure gets its own issue. It blocks {{final}} if it is a regression from {{previous}}, leaks a secret or data, or breaks an install path; anything else goes to a later release.
- A blocker means a fix on `main` and a new release candidate, with its own plan, which re-runs what the fix touches plus sections 1 and 2.
- **Sign-off:** every box ticked or explained, no open blocker. Then a maintainer merges the release pull request.
