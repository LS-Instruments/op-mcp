---
name: Release candidate test plan
about: The test plan of one release candidate, ticked as it is run (docs/release-candidate-testing.md)
title: "test: release-candidate test plan for {{version}}"
labels: area:testing
---

The test plan for **op-mcp {{version}}**, run before the release pull request of {{final}} is merged. [docs/release-candidate-testing.md](https://github.com/LS-Instruments/op-mcp/blob/main/docs/release-candidate-testing.md) says how to use it. A machine runs section 1 with one command; a person runs section 2 with the step-by-step guide in the comments below, without reading other documents.

{{previous_plan}}

## Scope

- **Under test:** {{version}} as published: PyPI `op-mcp=={{version}}`, `ghcr.io/ls-instruments/op-mcp:{{version}}`, and the assets of the [v{{version}} prerelease](https://github.com/LS-Instruments/op-mcp/releases/tag/v{{version}}) (`op-mcp.mcpb`, the skill zip, wheel, sdist).
- **Compared with:** {{previous}}, the release users have now.
- **OpenProject:** the supported majors are CI's job (the integration matrix). The tests here use one OpenProject container on the latest supported version, with made-up data only.
- **New in {{final}}, so tested for the first time:** _from the release pull request's notes: its features, and every breaking change (section 3)._

## 1. The machine part: `release_candidate.py test`

Once the candidate is published, Claude (or anyone with a clone) runs, and posts its report as a comment here:

```bash
uv run --no-project scripts/release_candidate.py test {{version}} --post
```

- [ ] CI on the release candidate's commit, and the Release workflow's dry run on `rc/{{version}}` and its run on the tag, passed.
- [ ] **publication:** PyPI (a final stays the default), GHCR (`latest` stays {{previous}} or a later final), the GitHub release (a prerelease, not _Latest_, its four assets), the `release` branch unmoved, the extension and the skill zip naming {{version}}, the attestations.
- [ ] **tools:** the published wheel's code is the tag's, file for file; the tag's integration suite against the OpenProject container.
- [ ] **evals:** the agent evals with and without the skill, on a subscription login (no API key).
- [ ] **install:** `uvx`, `uv tool install`, HTTP without Docker, Docker over HTTP with the refusals the docs promise, the plugin's pins.
- [ ] **upgrade:** the same stdio command and the same Docker settings on {{previous}}, then on {{version}}.

A check marked ⚠️ needs a person's look (the evals below their baseline, say): say in a comment why it is fine, or open an issue.

## 2. The person's part: the step-by-step guide

The guide is in the comments: `prepare` posted it, and Claude posts it again with the test OpenProject's numbers when it sets that OpenProject up (its step 1.2). Before the person starts, Claude writes its Part 4, the checks of what changed in {{final}}.

- [ ] **Claude Desktop, the extension, on Windows 11:** the update over {{previous}}, the settings dialog, the logs, the Python, the tools, the token in no log.
- [ ] **Run C** (Chat, Windows): the prompts (the short plan: prompt 1); in the full guide also the wrong token, and **run D** (Cowork, Windows).
- [ ] **What changed in {{final}}** (the guide's Part 4), with the checks to repeat on the Mac if it changed something platform-specific.
- [ ] Full guide only: **the skill on claude.ai**.
- [ ] Full guide only: **smoke tests on Windows 11:** **F** (no uv), **H** (manual configuration), **C** on Desktop from the Microsoft Store.
- [ ] Full guide only: **smoke tests on macOS:** **A** (Chat), **B** (Cowork), **E** (no uv), **G** (manual configuration).
- [ ] Claude removed the test OpenProject (`test --only client-check-cleanup`) before Desktop went back to a real one.
- [ ] The results, from the guide's template, posted here.

A run that can't be done is struck through with the reason. The short plan (a patch release whose extension and skill are unchanged since {{previous}}) strikes through the full guide's items with that reason.

## 3. Upgrade notes from {{previous}}

The release pull request's breaking changes, and the README's upgrade notes, are the reference.

- [ ] _one item per breaking change in the notes, each checked by hand from a working {{previous}} set-up_

## Recording and sign-off

- Link each result from a comment here, and tick its box.
- A failure gets its own issue. It blocks {{final}} if it is a regression from {{previous}}, leaks a secret or data, or breaks an install path; anything else goes to a later release.
- A blocker means a fix on `main` and a new release candidate, with its own plan, which re-runs what the fix touches plus section 1.
- **Sign-off:** every box ticked or explained, no open blocker. Then a maintainer merges the release pull request.
