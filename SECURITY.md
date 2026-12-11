# Security policy

## Reporting a vulnerability

Report a vulnerability in op-mcp privately, through GitHub: on this
repository's **Security** tab, choose **Report a vulnerability**
(<https://github.com/LS-Instruments/op-mcp/security/advisories/new>). Please
don't open a public issue or pull request for it.

Say which version you used (`op-mcp --version`, or the image tag), how op-mcp
was run (stdio, HTTP, the Docker image, the Claude plugin), and how to
reproduce the problem. The report, and the discussion with the maintainers,
stay private until a fix is released and the advisory is published.

A vulnerability in OpenProject itself, rather than in op-mcp, belongs to the
OpenProject project.

## Supported versions

Only the latest release is supported (ADR 0001, decision 8): fixes come in a
new release, not in older versions. Published versions stay installable from
PyPI and GHCR, without fixes.

## Deadlines

From 2.0.0 on (ADR 0001, decision 10, and section 6):

- a reachable vulnerability of High or Critical severity: a release within
  7 days;
- any other: the next release, within 30 days at most.

Until 2.0.0 is released, fixes are merged on `main` and ship with 2.0.0.

## What protects releases

- Dependencies are kept current by Dependabot and checked by pip-audit, an
  image scan and zizmor before each release and nightly (CONTRIBUTING.md,
  "Dependency updates and audits").
- Releases are built and published only by the release workflow, from
  `main`: to PyPI with Trusted Publishing and attestations, and to GHCR with
  a provenance attestation. [docs/http-server.md](docs/http-server.md#docker)
  ("Docker") shows how to verify an image with `gh attestation verify`.
- GitHub releases are immutable once published.
