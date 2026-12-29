# The mcpb CLI

`@anthropic-ai/mcpb`, the packer of MCP Bundles, pinned exactly to 2.1.2 in
`package.json`, with its lockfile ([ADR 0007](../../docs/adr/0007-desktop-and-cowork-install.md),
Q4). CI installs it with `npm ci` on Node 26 and runs only `mcpb validate`
and `mcpb pack`, on op-mcp's own files: the template in `bundle/` and the
bundle `scripts/build_bundle.py` writes from it (`release.yml`, `ci.yml`,
`install-smoke.yml`). Nothing of it ships: the bundle holds op-mcp's files
only. Dependabot updates the pin (`.github/dependabot.yml`), and a change here
runs the audit.

2.1.2 (2025-12-04) is the latest release. No later version exists to move to,
and the project has made no release since; the next one is a trigger to
revisit ADR 0007.

## Its open advisories

2.1.2's ranges hold three packages below their fixed versions, which
Dependabot can't update without a new mcpb release (mcpb#308). Their alerts
are dismissed in Dependabot as *tolerable risk*, with this reason:

| Advisory | Package | Severity | Why it doesn't reach op-mcp |
|---|---|---|---|
| [GHSA-mrhx-c7xc-m3w5](https://github.com/advisories/GHSA-mrhx-c7xc-m3w5) | zod 3.25.76 (fixed in 4.6.6) | high | Memory exhaustion while validating oversized constrained collections. mcpb validates only op-mcp's own manifest.json, a few kilobytes written in this repository, in CI. |
| [GHSA-ph9p-34f9-6g65](https://github.com/advisories/GHSA-ph9p-34f9-6g65) | tmp 0.0.33 (fixed in 0.2.6) | high | Path traversal through a temporary file's prefix or postfix. tmp comes in through the interactive prompts of `mcpb init` (`@inquirer/editor`, `external-editor`), which CI never runs. |
| [GHSA-52f5-9888-hmc6](https://github.com/advisories/GHSA-52f5-9888-hmc6) | tmp 0.0.33 (fixed in 0.2.4) | low | A temporary file written through a symbolic link `dir`. The same: only `mcpb init` reaches tmp. |

The CLI runs only in CI, on op-mcp's own files, and nothing of it is in what
op-mcp publishes.

**Rechecked** at each six-monthly horizon check (#263; January and July) and
on any mcpb release: is there a release that fixes them, and does CI still
run only `validate` and `pack` on op-mcp's own files? If either answer
changes, update the pin or reopen the alerts.
