# ADR 0009: Hold caio below 1.0

- **Status:** Accepted, 2026-12-28. The decision is in [Decision](#decision).
- **Issue:** [#660](https://github.com/LS-Instruments/op-mcp/issues/660)
- **Revisit:** 2027-07, with the six-monthly horizon check, or earlier if any of these happens ([#673](https://github.com/LS-Instruments/op-mcp/issues/673)):
  - caio 1.x again publishes a package that installs without a compiler on the systems below;
  - fastmcp or py-key-value-aio stops needing aiofile, or needs a release that requires caio 1.x;
  - an advisory affects caio 0.13 and is fixed only in 1.x.
- **Scope:** one upper cap on one indirect dependency, and the exception it needs. It amends [ADR 0001](0001-platform-baseline.md), section 2 (op-mcp declares only what it imports), for caio only.

Evidence marks: [V] verified on 2026-12-28 from the source named; [I] inferred.

## Context

**A fresh install of op-mcp 2.1.0 has to compile caio on older Linux systems, and fails where there is no C compiler.** On Debian 11 (glibc 2.31, aarch64) without one, `uv tool install --python 3.14 op-mcp==2.1.0` stops with ``linker `cc` not found``. The build downloads Rust by itself, so with gcc installed and internet access the same command succeeds, after compiling. With `caio<1` added it installs without a compiler [V: all three run in containers].

op-mcp doesn't use caio itself. It arrives through four packages [V: `uv tree`, PyPI metadata]:

`fastmcp` → `fastmcp-slim` → `py-key-value-aio[filetree]` → `aiofile` → `caio`

**What changed.** caio 0.13.0 and older publish, besides the compiled packages, one that installs anywhere (`py3-none-any`). caio 1.0.0 (2026-12-14) moved to a Rust extension and dropped it [V: [PyPI](https://pypi.org/project/caio/#files), [release notes](https://github.com/mosquito/caio/releases/tag/1.0.0)]. Building 1.x from source needs Rust 1.85 or later [V: caio's README], which the build fetches, and a C toolchain, which it doesn't [V]. aiofile 3.14.0, released the same day, requires caio 1.x, and a fresh install picks both [V].

**Who is affected.** caio 1.0.1 has ready-made packages for Python 3.14 on Windows x64, macOS on Apple Silicon, and Linux on x86_64 or ARM64 with glibc 2.34 or later, or musl 1.2 [V]. It has none for:

| System | Fresh install today | Supported by op-mcp |
|---|---|---|
| Linux with glibc older than 2.34 (Debian 11, Ubuntu 20.04, RHEL 8) | compiles; fails without a C compiler [V on Debian 11, I for the others] | yes: the README names no minimum |
| Windows on ARM, with an ARM Python | compiles; needs the Visual C++ build tools [I: no ready-made package exists; not run] | yes: the README says "Windows" |
| Intel Macs | already has to compile cryptography | no ([ADR 0001](0001-platform-baseline.md), decision 6) |

**Which installs.** `uvx`, `uv tool` and `pip` resolve the newest versions, so they are affected now. The plugin, the Claude Desktop extension and the Docker image use the release's locked versions, with caio 0.12.10, so they aren't [V: `uv.lock`, `plugins/op-mcp/constraints.txt`]. A lock refresh that moves caio to 1.x, such as Dependabot's #670 [V], would extend the problem to the plugin, and to the extension on Windows on ARM. The image is never affected: its glibc is new enough.

The maintainers chose to hold caio below 1.0 on #660 (2026-12-28), before these facts were collected.

**Why this needs a decision.** ADR 0001 (section 2) and `tests/test_dependencies.py` (#289) allow only dependencies that op-mcp imports, and a new version cap needs a record (CONTRIBUTING.md, "Architecture decisions").

## Options

**A. Declare `caio>=0.12.10,<1`, as a named exception.** The test gets a short list of exceptions with one entry, caio, and its reason and review issue. Every other package still has to be imported to be declared.

- Fixes every way of installing 2.2.0 and later; a pinned older release still needs `caio<1` added by hand. With the cap, a set of ready-made packages exists for all eight supported platforms tried: Linux glibc 2.28 and 2.31 on x86_64, 2.28 on aarch64, 2.34 and musl on x86_64, Windows x64 and ARM, and macOS on Apple Silicon [V: `uv pip compile --only-binary :all:`; installed only on Debian 11].
- Holds aiofile at 3.13.0, and both packages on lines that may get no more fixes [I: caio's repository states no support policy].
- If a later fastmcp needs caio 1.x, the installer would quietly pick an older fastmcp. Nothing reports that today, so the work includes a check for it. The nightly canary past each cap (#290) will try caio 1.x and most likely report that it passes from the first night [I]: it runs on a new glibc.
- Semver: patch. It narrows no documented support.

**B. No cap; document the minimum.** The README states glibc 2.34 for Linux and x64 for Windows, or gives `--with 'caio<1'` as the way round for older systems.

- Nothing to maintain, and caio stays current.
- A plain install keeps failing on those systems; users who find the workaround can still install.
- Semver: at least a minor, as when Intel Macs were dropped (ADR 0001, decision 6). It could be a major for the extension, since docs/versioning.md counts "dropping a platform" as breaking and its Windows on ARM would be affected after a lock refresh [I].

**C. Cap it in the lock only** (`[tool.uv] constraint-dependencies`).

- Needs no exception, since nothing is declared.
- Protects the plugin, the extension and the image, which aren't broken today, but not `uvx`, `uv tool` or `pip`, which are.
- Semver: none.

**D. Do nothing.** Fresh installs on the systems above keep failing without a compiler, and the next lock refresh extends that to the plugin and to the extension on Windows on ARM. Semver: none as a change, but that refresh then has B's impact without its notice.

**E. Ask caio to fix it:** packages for an older glibc and for Windows on ARM, or the universal package again; caio's README says its Python backend runs without a compiled extension. No such request was found among its issues [V]. It repairs nothing until caio releases it, but it goes well with A and is the likeliest way to lift the cap [I]. Semver: none.

| Component | Version today | Latest | Declared range | Support horizon / end of life | Alternatives |
|---|---|---|---|---|---|
| caio | 0.12.10 locked; 1.0.1 in a fresh install | 1.0.1 (2026-12-26) | none; A declares `>=0.12.10,<1` | no policy published; last 0.x release 0.13.0 (2026-12-13) ([PyPI](https://pypi.org/project/caio/#history)) | none op-mcp can choose: aiofile requires it |
| aiofile | 3.12.3 locked; 3.14.0 in a fresh install | 3.14.0 (2026-12-14) | none; A holds it at 3.13.0 | no policy published ([PyPI](https://pypi.org/project/aiofile/#history)) | none op-mcp can choose: py-key-value-aio's `filetree` extra requires it |

## Recommendation

**Option A, together with E.** A is the only option that makes a plain install work again on the affected systems, it costs one line that is easy to remove, and the exception stays limited to one named package. Option B gives up systems op-mcp has no reason of its own to drop. Option C protects only the installs that already work.

The cost to accept is that caio and aiofile stay on older versions until the review.

## Decision

Taken by the maintainers on 2026-12-28 ([#660 comment](https://github.com/LS-Instruments/op-mcp/issues/660#issuecomment-8156969357)): **option A**. `caio>=0.12.10,<1` is declared, as a named exception to ADR 0001's rule that op-mcp declares only what it imports. The exception is for caio alone.

This differs from the recommendation in one point: **option E, the request to caio's maintainers, is left out**, because it isn't expected to have any result.

## Consequences

- **Work,** all in #660 and shipped in 2.2.0:
  - the cap in `pyproject.toml`, the exception in `tests/test_dependencies.py`, and a lock refresh within the cap;
  - a check that op-mcp installs on a Linux with an older glibc and no compiler;
  - a check in the newest-dependencies run that the fastmcp it installs is the newest release in range;
  - the "Dependencies" section of docs/versioning.md, which says op-mcp declares the packages it imports.
- **ADR 0001's** Status line gains "Amended by ADR 0009", with the note in docs/adr/README.md.
- **Until 2.2.0,** and for pinned older releases, users on the affected systems can add `--with 'caio<1'` to `uvx` or `uv tool install`, or `'caio<1'` to a `pip install`.
- **Cap set:** `caio <1`, reviewed in #673, 2027-07.
- **Ruled out:** nothing for later. Removing the cap needs no new record once a revisit event has happened.
- **Semver:** patch.
- **A sign the decision is wrong:** a fresh install picks an older fastmcp than the newest one in range because of this cap (the new check shows it), or an advisory in caio 0.13 has no fix below 1.0.
