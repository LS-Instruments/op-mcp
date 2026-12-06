# Changelog

## [2.0.0](https://github.com/LS-Instruments/op-mcp/compare/v1.1.0...v2.0.0) (2026-12-06)


### ⚠ BREAKING CHANGES

* **work-packages:** add_work_package_comment(internal=True) now fails with "Unavailable:" on OpenProject 15.x and 16.0.x, and posts nothing, instead of posting a public comment and reporting it as internal.
* **settings:** `op-mcp --transport http --host ""` now listens on every interface, IPv4 and IPv6, even when MCP_HTTP_HOST is set (1.x fell back to MCP_HTTP_HOST, or 0.0.0.0, IPv4 only). `op-mcp --transport http --port 0` now picks a free port (1.x fell back to MCP_HTTP_PORT, or 8000). Importing openproject_mcp.server no longer configures logging or builds the server: `mcp` is built, and its settings checked, on first access.
* **settings:** the settings file (--env-file, or .env in the current directory) sets op-mcp's own settings only; op-mcp no longer copies it into the process environment, for the op-mcp command or the openproject_mcp.server:mcp entry point. Variables for other programs in it stop applying: SSL_CERT_FILE or SSL_CERT_DIR (a company CA bundle for TLS to OpenProject), FORWARDED_ALLOW_IPS (uvicorn), and FASTMCP_* in an --env-file. Set them in the environment; op-mcp logs a warning naming any it finds in the file. FastMCP still reads FASTMCP_* from .env in the current directory itself.
* **settings:** invalid settings stop op-mcp at start-up, on every transport (stdio included), and make the entry point openproject_mcp.server:mcp raise ConfigurationError when first used, with one line naming each variable: an MCP_API_KEYS entry that is not key:Name (it used to be skipped); an MCP_ALLOW_UNAUTHENTICATED other than exactly 1, 0 or empty (true or yes used to mean "off"); an OPENPROJECT_PROXY that is not http(s)://host[:port] (//host:port used to reach the proxy); an MCP_HTTP_HOST or --host with a scheme, path or port, or an MCP_HTTP_PORT or --port outside 0-65535 (over stdio and for the entry point these used to be ignored); an OP_MCP_FILES_DIR that is not an existing directory (each file call used to fail; a relative one is now resolved against the directory op-mcp starts in, not at each call). Setting names are matched exactly, in upper case: lower- or mixed-case OPENPROJECT_URL, OPENPROJECT_API_KEY, OPENPROJECT_PROXY and LOG_LEVEL used to work and are now ignored.
* **http:** `op-mcp --transport http` listens on 127.0.0.1 by default (was 0.0.0.0); to serve other machines set MCP_HTTP_HOST=0.0.0.0 or --host. Listening on any address other than loopback (127.0.0.0/8, ::1, localhost), the Docker image included, it refuses to start unless the new setting MCP_ALLOWED_HOSTS lists the host names clients use (e.g. MCP_ALLOWED_HOSTS=mcp.example.com; names, IP addresses, *.example.com, or * for any Host), and a malformed MCP_ALLOWED_HOSTS stops it on any address. Every request, /health included, is checked before the client key: a Host that is not localhost, 127.0.0.1, ::1, the address the request arrived on or a listed name gets 421 Misdirected Request, and an Origin that is neither the request's own nor loopback to loopback gets 403 Forbidden Origin (under *, any Origin on a name only * admits). FASTMCP_HTTP_HOST_ORIGIN_PROTECTION, FASTMCP_HTTP_ALLOWED_HOSTS and FASTMCP_HTTP_ALLOWED_ORIGINS have no effect on op-mcp.
* **http:** the HTTP transport is stateless. op-mcp --transport http and the Docker image no longer assign an Mcp-Session-Id; GET /mcp (the server-to-client event stream) answers 405 even without a client key, and DELETE /mcp answers 405; the MCP SDK's 30-minute idle-session lifetime and 10,000-session cap no longer apply. MCP clients need no change: sessions are optional in 2025-11-25 and gone in 2026-07-28. FASTMCP_STATELESS_HTTP no longer has any effect on op-mcp.
* **errors:** failures that are not the caller's fault now start with "Internal error:" instead of "Invalid input:". That covers a result that can't be built from OpenProject's response (a result model that can't hold a value, ADR 0003), a link in OpenProject's response op-mcp can't follow (get_work_package_allowed_values), a malformed value OpenProject sent (an ID or a duration op-mcp can't parse), and any other ValueError raised inside op-mcp. Errors for arguments the schema rejects, for values op-mcp checks (such as percentage_done_min greater than percentage_done_max), and for OpenProject's 400 and 422 answers still start with "Invalid input:".
* **versioning:** from 2.0.0 the operator interface (command-line options, transports, settings, HTTP headers and endpoints, the Docker image and the entry point openproject_mcp.server:mcp) follows semantic versioning, as docs/versioning.md lists it. The 2.0.0 removals of the SSE transport, of FASTMCP_SERVER_AUTH and of FastMCP's runners are breaking changes under it.
* **cli:** the SSE transport is removed: `op-mcp --transport sse` now exits with an error. Use `--transport http` and connect clients to http://<host>:<port>/mcp. Running op-mcp through `fastmcp run`, on FastMCP Cloud or through `mcp.http_app()` is no longer documented or supported; use `op-mcp --transport http`, the Docker image, or the entry point
* **deps:** FASTMCP_SERVER_AUTH is no longer supported (fastmcp 4 does not read it; #281 removes the rest). If it is set without MCP_API_KEYS, op-mcp refuses to start over HTTP or SSE, and a server run another way rejects every request, even with MCP_ALLOW_UNAUTHENTICATED=1. Set MCP_API_KEYS instead.

### Features

* **cli:** remove the SSE transport; document one embedding entry point ([#281](https://github.com/LS-Instruments/op-mcp/issues/281)) ([b79f698](https://github.com/LS-Instruments/op-mcp/commit/b79f698d893ab8f30521b7c4ba570a2d8176faaa))
* **compat:** support OpenProject 15-18; 14 drops out ([#269](https://github.com/LS-Instruments/op-mcp/issues/269)) ([7001937](https://github.com/LS-Instruments/op-mcp/commit/7001937d6461e59db4ffeba407b95cfb36664fa4))
* **compat:** use the /workspaces endpoints on OpenProject 17+ ([#270](https://github.com/LS-Instruments/op-mcp/issues/270)) ([7e3015d](https://github.com/LS-Instruments/op-mcp/commit/7e3015df8ef7ce2f548d07a71bd2487824815a32))
* **errors:** report internal faults as "Internal error", not "Invalid input" ([#275](https://github.com/LS-Instruments/op-mcp/issues/275)) ([31e625c](https://github.com/LS-Instruments/op-mcp/commit/31e625c17d9a775c14c59721e9be3d83dfe985d8))
* **http:** check Host and Origin, and listen on 127.0.0.1 by default ([#280](https://github.com/LS-Instruments/op-mcp/issues/280)) ([5d2c75f](https://github.com/LS-Instruments/op-mcp/commit/5d2c75f9aabc9c1b5fc723dbbafc168965e41355))
* **http:** serve HTTP statelessly ([#280](https://github.com/LS-Instruments/op-mcp/issues/280)) ([8803b1c](https://github.com/LS-Instruments/op-mcp/commit/8803b1cf10ef204a91e6ea010bb839e288d03d04))
* **news:** structured output for the news tools ([#319](https://github.com/LS-Instruments/op-mcp/issues/319)) ([66d43f4](https://github.com/LS-Instruments/op-mcp/commit/66d43f47a09c7f081179b6bcf2143544a9737c48))
* **projects:** report portfolios and programs as such ([#270](https://github.com/LS-Instruments/op-mcp/issues/270)) ([2c5223f](https://github.com/LS-Instruments/op-mcp/commit/2c5223f90ac2a337d438f170248e078e4c326ad1))
* **settings:** refuse invalid settings at start-up, on every transport ([#279](https://github.com/LS-Instruments/op-mcp/issues/279)) ([9ab84ce](https://github.com/LS-Instruments/op-mcp/commit/9ab84ce2a82f26484e0e82cbd809a5011d0de7b8))
* **settings:** the settings file sets op-mcp's settings only ([#279](https://github.com/LS-Instruments/op-mcp/issues/279)) ([c4d4812](https://github.com/LS-Instruments/op-mcp/commit/c4d48120df8ab26a48ae52ae5eec31f51daf6782))
* **work-packages:** accept project-based work package IDs such as PROJ-42 ([#283](https://github.com/LS-Instruments/op-mcp/issues/283)) ([b2224d3](https://github.com/LS-Instruments/op-mcp/commit/b2224d31bfa133c0d043f7425f6321ef484dfaf6))


### Bug Fixes

* **compat:** an unparseable OpenProject version is unknown, not supported ([#359](https://github.com/LS-Instruments/op-mcp/issues/359)) ([854b449](https://github.com/LS-Instruments/op-mcp/commit/854b4495c4fc69f559ccaea8c36fb1db6436ba5b))
* **conformance:** catch dead expected failures, keep the suite's errors, fit the time limits ([#276](https://github.com/LS-Instruments/op-mcp/issues/276)) ([913d5aa](https://github.com/LS-Instruments/op-mcp/commit/913d5aa4769d31d6bc7113de8556ebcdc2470fae))
* **errors:** a path the file system can't encode is "Invalid input" ([#275](https://github.com/LS-Instruments/op-mcp/issues/275)) ([f891cb4](https://github.com/LS-Instruments/op-mcp/commit/f891cb4bb342faeff3ac645550127fe7a8250acc))
* **errors:** a project_id int() refuses is not "Internal error" ([#275](https://github.com/LS-Instruments/op-mcp/issues/275)) ([2a1959f](https://github.com/LS-Instruments/op-mcp/commit/2a1959fbc34e03af1d6734bb3a54dd3e14d25e92))
* **errors:** say that a rejected API key may have expired; name scope errors ([#285](https://github.com/LS-Instruments/op-mcp/issues/285)) ([e7cc397](https://github.com/LS-Instruments/op-mcp/commit/e7cc3975a5dd8be6725ad80333a212f7cdec00fe))
* **http:** a trailing dot names the same host; pin the loopback-Origin rule ([#280](https://github.com/LS-Instruments/op-mcp/issues/280)) ([17bf83e](https://github.com/LS-Instruments/op-mcp/commit/17bf83ea104e260cec9ecdb13698ea2e67a3daca))
* **http:** name the hosts listed with * on the startup line ([#280](https://github.com/LS-Instruments/op-mcp/issues/280)) ([d02846e](https://github.com/LS-Instruments/op-mcp/commit/d02846e6d708cca99229f2be331c87b82941d1ee))
* **memberships:** read a member's kind from the link's resource segment ([#353](https://github.com/LS-Instruments/op-mcp/issues/353)) ([19624e4](https://github.com/LS-Instruments/op-mcp/commit/19624e49a1d8db37d0161c62aee228e606ac24a2))
* **news:** say that a news write happened when its answer can't be read ([015cf9b](https://github.com/LS-Instruments/op-mcp/commit/015cf9ba691c9b78427b69de327a4703bffe849c)), closes [#347](https://github.com/LS-Instruments/op-mcp/issues/347)
* only ASCII digits count as an ID in a link ([#358](https://github.com/LS-Instruments/op-mcp/issues/358)) ([d6a2529](https://github.com/LS-Instruments/op-mcp/commit/d6a2529ae0af6684ae9f3e2181cd7de84a41c954))
* **projects:** only the API path names a portfolio or program ([#270](https://github.com/LS-Instruments/op-mcp/issues/270)) ([9ff0066](https://github.com/LS-Instruments/op-mcp/commit/9ff006605b31ca7d6e5cbaa1f678e4c51470f4dd))
* **settings:** never log a pasted key or a proxy password; one line for an unknown ~user ([#279](https://github.com/LS-Instruments/op-mcp/issues/279)) ([261826f](https://github.com/LS-Instruments/op-mcp/commit/261826f3d97a6255ae7bc8ac8b8f2aa8d2a6f664))
* **settings:** one line naming the variable instead of a traceback; --port 0 honoured ([#279](https://github.com/LS-Instruments/op-mcp/issues/279)) ([01887a0](https://github.com/LS-Instruments/op-mcp/commit/01887a08f40935661d165fde8476f89724f956fa))
* **skill:** delete the follows relations inside a subtree before deleting it ([#385](https://github.com/LS-Instruments/op-mcp/issues/385)) ([49f36f1](https://github.com/LS-Instruments/op-mcp/commit/49f36f148976eca76b2afb37504f2bf2279379af))
* **skill:** the Delete and Change-work recipes read what they propose to change ([18202b6](https://github.com/LS-Instruments/op-mcp/commit/18202b6e5a3aae357a4d9eef7665013be0aa1c04))
* **sprints:** read a sprint's status from its URN, and count the work packages that came back ([#351](https://github.com/LS-Instruments/op-mcp/issues/351)) ([9665631](https://github.com/LS-Instruments/op-mcp/commit/96656319b60c6ae3f31a160551435751f564b72e))
* **sprints:** say when a sprint has no dates, and how many were scanned when a scan stops early ([#357](https://github.com/LS-Instruments/op-mcp/issues/357)) ([3a165e7](https://github.com/LS-Instruments/op-mcp/commit/3a165e7d74e8ecd1086a77b64d7cbe39415bae10))
* **time_entries:** print each entry's work package, user and activity from its links ([#354](https://github.com/LS-Instruments/op-mcp/issues/354)) ([2ec062a](https://github.com/LS-Instruments/op-mcp/commit/2ec062a87285298c3acaca8b017c232b65cc67ae))
* **users:** drop get_role's permissions block, which OpenProject never sends ([#352](https://github.com/LS-Instruments/op-mcp/issues/352)) ([da288fc](https://github.com/LS-Instruments/op-mcp/commit/da288fc96254d73e9e9f747fb1729c4c8047b3a9))
* **work-packages:** a blank status_ids means every status over MCP too ([#314](https://github.com/LS-Instruments/op-mcp/issues/314)) ([f55d516](https://github.com/LS-Instruments/op-mcp/commit/f55d516394d4254b962b76d829c01803cebfc17f))
* **work-packages:** a page past the end keeps the total in its header ([#233](https://github.com/LS-Instruments/op-mcp/issues/233)) ([a55f04b](https://github.com/LS-Instruments/op-mcp/commit/a55f04b867167585385d2e4712ed95e738a5fc51))
* **work-packages:** activities name the user who made each change ([#355](https://github.com/LS-Instruments/op-mcp/issues/355)) ([3cb7d8e](https://github.com/LS-Instruments/op-mcp/commit/3cb7d8e6fb8cf5c71e93a27fac2c4b751be633d9))
* **work-packages:** allowed values and write results print the real values; track target versions ([#350](https://github.com/LS-Instruments/op-mcp/issues/350)) ([9ae18ba](https://github.com/LS-Instruments/op-mcp/commit/9ae18bad0df32f8cfc4cb9a322c047d8062f2127))
* **work-packages:** allowed values name list custom-field options and parent candidates ([#356](https://github.com/LS-Instruments/op-mcp/issues/356)) ([792a7b3](https://github.com/LS-Instruments/op-mcp/commit/792a7b32a022faf26aa973b611afe8b156b63714))
* **work-packages:** list headers count the whole result, not the page ([#233](https://github.com/LS-Instruments/op-mcp/issues/233)) ([ebe8f09](https://github.com/LS-Instruments/op-mcp/commit/ebe8f090a92c73dded283aeeed9425c3ea663a63))
* **work-packages:** refuse internal comments where OpenProject can't store them ([#349](https://github.com/LS-Instruments/op-mcp/issues/349)) ([f2af198](https://github.com/LS-Instruments/op-mcp/commit/f2af198234dc5aa74885dff55a5e28f8e2e8c7c8))
* **work-packages:** report observed-in versions a project move drops ([#350](https://github.com/LS-Instruments/op-mcp/issues/350)) ([2eac5de](https://github.com/LS-Instruments/op-mcp/commit/2eac5de899c10f88eb66f8d27bfde92e8932acea))
* **work-packages:** show a version once when OpenProject sends both version links ([#350](https://github.com/LS-Instruments/op-mcp/issues/350)) ([7e4da4a](https://github.com/LS-Instruments/op-mcp/commit/7e4da4a9e8cddb14710a7c08e18b05f29b10994c))


### Security

* **transport:** never log or show a password in the OpenProject or proxy URL ([#282](https://github.com/LS-Instruments/op-mcp/issues/282)) ([d1e8486](https://github.com/LS-Instruments/op-mcp/commit/d1e8486c22723170fcacf1e99d02dfc7c414c7ee))


### Packaging

* **deps:** add jsonschema to the dev extra ([#318](https://github.com/LS-Instruments/op-mcp/issues/318)) ([e3575b7](https://github.com/LS-Instruments/op-mcp/commit/e3575b76531885648557ddf4a182fcddeb0c0d54))
* **deps:** declare what op-mcp imports, drop what it doesn't, set floors and caps ([#289](https://github.com/LS-Instruments/op-mcp/issues/289)) ([07d4087](https://github.com/LS-Instruments/op-mcp/commit/07d4087a2dcd86c592e1889ddf9a88bebdb24432))
* **deps:** move to fastmcp 4 on mcp 2 ([#262](https://github.com/LS-Instruments/op-mcp/issues/262)) ([4f290b2](https://github.com/LS-Instruments/op-mcp/commit/4f290b242230666069081c3af3842ee22d20302f))
* **docker:** pin the base images by digest ([#271](https://github.com/LS-Instruments/op-mcp/issues/271)) ([3731393](https://github.com/LS-Instruments/op-mcp/commit/37313930a15e431550f1d82b3b24ea0808e56084))
* **plugin:** pin the plugin's dependencies to the release's uv.lock ([#284](https://github.com/LS-Instruments/op-mcp/issues/284)) ([2a090f9](https://github.com/LS-Instruments/op-mcp/commit/2a090f97571c5a9292f437380c32525706947dcb))


### Documentation

* **settings:** name the --host "" and --port 0 changes; MCP_ALLOWED_HOSTS not applied before [#280](https://github.com/LS-Instruments/op-mcp/issues/280) ([#279](https://github.com/LS-Instruments/op-mcp/issues/279)) ([8d22a6d](https://github.com/LS-Instruments/op-mcp/commit/8d22a6d3837c51d7a72e5bd152187687d0f66c2d))
* **versioning:** the operator interface in the semver contract ([#273](https://github.com/LS-Instruments/op-mcp/issues/273)) ([41ef14b](https://github.com/LS-Instruments/op-mcp/commit/41ef14b92e42c0cb1ffdea4fe495d8ef3a6d661e))

## [1.1.0](https://github.com/LS-Instruments/op-mcp/compare/v1.0.2...v1.1.0) (2026-12-05)


### Features

* **connection:** say when the API key belongs to the System user ([dcccb94](https://github.com/LS-Instruments/op-mcp/commit/dcccb94b5861f9101bdb7cef17685327b2d71881)), closes [#236](https://github.com/LS-Instruments/op-mcp/issues/236)
* **dist:** ship the skill as a Claude Code plugin and a release zip ([#185](https://github.com/LS-Instruments/op-mcp/issues/185)) ([489fca2](https://github.com/LS-Instruments/op-mcp/commit/489fca29255bd509819a6113b44a4c2753aba7a6))
* **memberships:** role_ids accept the same forms as other ID lists ([14cdba5](https://github.com/LS-Instruments/op-mcp/commit/14cdba5148800bdb17fb5e842e47450d3757c3b3)), closes [#231](https://github.com/LS-Instruments/op-mcp/issues/231)
* **relations:** say when the two work packages are already related ([a796c4f](https://github.com/LS-Instruments/op-mcp/commit/a796c4f13080b0b7c2a74f58478f59557e0956a5)), closes [#238](https://github.com/LS-Instruments/op-mcp/issues/238)
* **server:** send MCP instructions with OpenProject's behaviour across tools ([#183](https://github.com/LS-Instruments/op-mcp/issues/183)) ([88fe89c](https://github.com/LS-Instruments/op-mcp/commit/88fe89c1160f2cf3c66b48753d2a69ae4b132568))
* **skill:** add the openproject-project-management skill ([#184](https://github.com/LS-Instruments/op-mcp/issues/184)) ([9414e46](https://github.com/LS-Instruments/op-mcp/commit/9414e4622dcb3a7473f7a00fd59547c37d53a38b))
* **work-packages:** show % complete in every list entry ([5c8c538](https://github.com/LS-Instruments/op-mcp/commit/5c8c53883a853e4df5e13ed1f3c2a024ea8dd457)), closes [#237](https://github.com/LS-Instruments/op-mcp/issues/237)


### Removals

* **reports:** the experimental `generate_weekly_report` tool, deprecated in 1.0.2, is removed. Use the work package, time entry and version tools (`list_work_packages`, `search_work_packages`, `list_time_entries`, `list_versions`) to gather the facts for a report, and let the client write it; the project-management skill shows how ([e048e90](https://github.com/LS-Instruments/op-mcp/commit/e048e90f043eb854398a12636d6825c13c23f6cd)), closes [#224](https://github.com/LS-Instruments/op-mcp/issues/224)


### Bug Fixes

* **server:** a manual successor switches to automatic only from OpenProject 15 ([#183](https://github.com/LS-Instruments/op-mcp/issues/183)) ([4f60fc0](https://github.com/LS-Instruments/op-mcp/commit/4f60fc0dd44a9bbc3b0fc23931dc5427059dab71))
* **server:** keep the instructions to what the tests check ([#183](https://github.com/LS-Instruments/op-mcp/issues/183)) ([5b8098c](https://github.com/LS-Instruments/op-mcp/commit/5b8098cd168e8e84b9f250e5a1258246d335a1b9))
* **skill:** apply the re-review of the fixes ([#184](https://github.com/LS-Instruments/op-mcp/issues/184)) ([b27bd85](https://github.com/LS-Instruments/op-mcp/commit/b27bd85dc95a2dd6976db5bdfabf2b5d15716bde))
* **skill:** apply the review of the acceptance run ([#184](https://github.com/LS-Instruments/op-mcp/issues/184)) ([efee565](https://github.com/LS-Instruments/op-mcp/commit/efee565e7614fb9b14d95847f1d50795c1c83bf4))


### Security

* **deps:** refresh uv.lock, fixing 110 of 113 known advisories ([#265](https://github.com/LS-Instruments/op-mcp/issues/265)) ([c2b59fa](https://github.com/LS-Instruments/op-mcp/commit/c2b59fa85bed69692fffe0f6a907d8ce587a81c5)). Three advisories remain until op-mcp moves to fastmcp 4 in 2.0.0 ([#262](https://github.com/LS-Instruments/op-mcp/issues/262)): PYSEC-2026-2475 and PYSEC-2026-2476 in fastmcp 2.14.7, and PYSEC-2026-2447 in diskcache 5.6.3. With mcp 1.30, the HTTP transport now expires idle sessions after 30 minutes and accepts at most 10,000; a client then reconnects with a new session. cryptography 51 publishes no Intel-Mac wheels, so **macOS support is Apple Silicon only** ([#230](https://github.com/LS-Instruments/op-mcp/issues/230))


### Packaging

* require Python 3.14 (requires-python &gt;=3.14) and target it in ruff and mypy ([6e0bbcc](https://github.com/LS-Instruments/op-mcp/commit/6e0bbccd0c17094136d73e15ffcc5b5da1cee8bb)), closes [#209](https://github.com/LS-Instruments/op-mcp/issues/209). op-mcp 1.1.0 requires Python 3.14 or later, so pip or uv on an older Python installs 1.0.2 instead. Start it with `uvx --python 3.14 op-mcp==1.1.0`

## [1.0.2](https://github.com/LS-Instruments/op-mcp/compare/v1.0.1...v1.0.2) (2026-12-04)


### Bug Fixes

* **output:** booleans as Yes/No, one list header, 404 hint asks for the ID ([02f9c24](https://github.com/LS-Instruments/op-mcp/commit/02f9c248cc49d0deee517044a25668e0e33ed365)), closes [#194](https://github.com/LS-Instruments/op-mcp/issues/194)
* **params:** accept quoted or bracketed ID-list strings, with a clear error ([0058ddd](https://github.com/LS-Instruments/op-mcp/commit/0058dddda8214d8554dff76ce99325c84571ebf2)), closes [#195](https://github.com/LS-Instruments/op-mcp/issues/195)
* **params:** drop any Unicode whitespace around ID-list elements again ([ed44217](https://github.com/LS-Instruments/op-mcp/commit/ed4421704651ae84bcb3417b5a87b7cc2baab387)), closes [#195](https://github.com/LS-Instruments/op-mcp/issues/195)
* **relations:** show a lag of 0 ([d3c5ac7](https://github.com/LS-Instruments/op-mcp/commit/d3c5ac785fef5c1a229473db70e7ef2f4c5dd240)), closes [#193](https://github.com/LS-Instruments/op-mcp/issues/193)
* **reports:** weekly report appendix shows the project health again ([bbc19a2](https://github.com/LS-Instruments/op-mcp/commit/bbc19a2228ea81b55336cf2add9672fae64c0ea6)), closes [#217](https://github.com/LS-Instruments/op-mcp/issues/217)
* **reports:** weekly report dates done work by its last update, ETAs by due date or milestone date ([db6432c](https://github.com/LS-Instruments/op-mcp/commit/db6432cf3ce6bf65734a14dd1590bb5598342b9a)), closes [#197](https://github.com/LS-Instruments/op-mcp/issues/197)
* **roles:** mark the built-in and global roles list_roles shows ([afa5763](https://github.com/LS-Instruments/op-mcp/commit/afa576315e9ef1ca4f2beb4c66fe0060971d081d)), closes [#196](https://github.com/LS-Instruments/op-mcp/issues/196)
* **work-packages:** percentage_done_min and max together keep both bounds ([a173410](https://github.com/LS-Instruments/op-mcp/commit/a173410508d677373782936b18c3bf3d60688ab0)), closes [#228](https://github.com/LS-Instruments/op-mcp/issues/228)
* **work-packages:** say that percentage_done filters leave out unset progress ([dc71d86](https://github.com/LS-Instruments/op-mcp/commit/dc71d86eb4fbb042d7b57ced2fa386b3e15b932e)), closes [#192](https://github.com/LS-Instruments/op-mcp/issues/192)


### Deprecations

* **reports:** `generate_weekly_report` is deprecated and will be removed in op-mcp 1.1.0; every report now starts with a note saying so. Use the work package, time entry and version tools to gather the facts for a report instead ([4e9b5a8](https://github.com/LS-Instruments/op-mcp/commit/4e9b5a8)), closes [#225](https://github.com/LS-Instruments/op-mcp/issues/225)


### Packaging

* pin Python 3.14 (.python-version, lock, Docker image) ([ad3521f](https://github.com/LS-Instruments/op-mcp/commit/ad3521fbb6963b5ffb2faeaa6adbcee9df26ce94)), closes [#207](https://github.com/LS-Instruments/op-mcp/issues/207). op-mcp now supports one Python version, 3.14: start it with `uvx --python 3.14 op-mcp==1.0.2` (Claude Desktop: `"args": ["--python", "3.14", "op-mcp==1.0.2"]`). Without `--python`, uv may pick a newer Python for which some dependencies have no ready-made packages.

## [1.0.1](https://github.com/LS-Instruments/op-mcp/compare/v1.0.0...v1.0.1) (2026-12-02)


### Bug Fixes

* **output:** get_work_package says "Progress: not set" instead of "None%" ([25d31e5](https://github.com/LS-Instruments/op-mcp/commit/25d31e53bdf36a9f841b31841f0c248871a2bc4e))
* **output:** get_work_package states when a work package has no parent ([#175](https://github.com/LS-Instruments/op-mcp/issues/175)) ([cbf826f](https://github.com/LS-Instruments/op-mcp/commit/cbf826f6c0f3af8fe0f7c3c2eb583615402b5d9e))
* **projects:** get_project shows the parent project ([#178](https://github.com/LS-Instruments/op-mcp/issues/178)) ([a843274](https://github.com/LS-Instruments/op-mcp/commit/a8432741c2a5eb61b5448c76ae10b6303837851e))
* **relations:** show both work packages of every listed relation ([#172](https://github.com/LS-Instruments/op-mcp/issues/172)) ([0127d82](https://github.com/LS-Instruments/op-mcp/commit/0127d829223e35a3c51e96eac6b37a417d77a45c))
* **scheduling:** don't claim relations leave a manual work package alone; count rescheduled work packages plainly ([#176](https://github.com/LS-Instruments/op-mcp/issues/176)) ([7dacac6](https://github.com/LS-Instruments/op-mcp/commit/7dacac61d91ff22e8973a541c64e0998e99fc3fb))
* **scheduling:** read all children when the server sends smaller pages ([#176](https://github.com/LS-Instruments/op-mcp/issues/176)) ([3120367](https://github.com/LS-Instruments/op-mcp/commit/3120367db23d8ae02bc27d1d545f3efc8109c539))
* **scheduling:** report the parent chain OpenProject reschedules on create ([#176](https://github.com/LS-Instruments/op-mcp/issues/176)) ([3b6e9ad](https://github.com/LS-Instruments/op-mcp/commit/3b6e9adb43925a962e522313b8af2ca6cc3cfa3d))
* **scheduling:** report work packages OpenProject rescheduled as a side effect ([#176](https://github.com/LS-Instruments/op-mcp/issues/176)) ([0ae54f7](https://github.com/LS-Instruments/op-mcp/commit/0ae54f73414605c6337d3a5cec7912bde623d4c9))
* **scheduling:** say "changed the schedule" so mode-only changes fit the heading ([#176](https://github.com/LS-Instruments/op-mcp/issues/176)) ([154e734](https://github.com/LS-Instruments/op-mcp/commit/154e734d16c24a832d1ce16c1220c9226d0e1469))
* **work-packages:** create/update answers show what OpenProject set and what changed ([#175](https://github.com/LS-Instruments/op-mcp/issues/175)) ([5f4aab4](https://github.com/LS-Instruments/op-mcp/commit/5f4aab464669de9ea0e80b0fa78c149baec57d1b))
* **work-packages:** give the milestone date hint only when the dates were refused ([#174](https://github.com/LS-Instruments/op-mcp/issues/174)) ([7994c78](https://github.com/LS-Instruments/op-mcp/commit/7994c78f3de0283c928c2f34bc695313bf3c1ead))
* **work-packages:** make no_parent_only work by filtering top-level rows in the tool ([#173](https://github.com/LS-Instruments/op-mcp/issues/173)) ([35b26fb](https://github.com/LS-Instruments/op-mcp/commit/35b26fb45aee64b181345749fe078b52ba41cb2e))
* **work-packages:** say the scheduling-mode rule applies from OpenProject 15 ([#174](https://github.com/LS-Instruments/op-mcp/issues/174)) ([4626656](https://github.com/LS-Instruments/op-mcp/commit/462665659a5ac6a8132749d0f44085fbbdabf533))
* **work-packages:** show long-text and multi-value custom fields in create/update answers ([#175](https://github.com/LS-Instruments/op-mcp/issues/175)) ([33c3b77](https://github.com/LS-Instruments/op-mcp/commit/33c3b7709bc58e60286c0ea815d4fc2361efe395))
* **work-packages:** show milestone dates and the scheduling mode ([#174](https://github.com/LS-Instruments/op-mcp/issues/174)) ([f81c63e](https://github.com/LS-Instruments/op-mcp/commit/f81c63e5d2e61fafc6cab46d5f1ef9a27ab2d71d))
* **work-packages:** the delete answer lists descendants OpenProject kept ([#177](https://github.com/LS-Instruments/op-mcp/issues/177)) ([d1ddf0d](https://github.com/LS-Instruments/op-mcp/commit/d1ddf0db1fd482ea5eec780c352f129af624ce95))
* **work-packages:** the delete answer lists what was deleted with it ([#177](https://github.com/LS-Instruments/op-mcp/issues/177)) ([b33950d](https://github.com/LS-Instruments/op-mcp/commit/b33950dde40996e8d12627995adb5ec5168c4549))


### Performance

* **scheduling:** read less, and concurrently, before a scheduling write ([#176](https://github.com/LS-Instruments/op-mcp/issues/176)) ([ae446d6](https://github.com/LS-Instruments/op-mcp/commit/ae446d6ec6cc8c11831b6fdf79b7938a9bf07c83))
* **work-packages:** stop the no_parent_only scan once the page is full ([#173](https://github.com/LS-Instruments/op-mcp/issues/173)) ([a073be0](https://github.com/LS-Instruments/op-mcp/commit/a073be09c2659befe40c7dfc2f2dcc62a83943df))

## [1.0.0](https://github.com/LS-Instruments/op-mcp/compare/a3a71f482574...v1.0.0) (2026-12-02)


### ⚠ BREAKING CHANGES

* **work-packages:** the four helper tools are removed; use update_work_package(assignee_id=... | parent_id=... | clear=[...]) and create_work_package(parent_id=...).
* **reports:** get_report_data, generate_this_week_report, generate_last_week_report and generate_weekly_report's format are removed; use generate_weekly_report (weeks_ago for this/last week). The report tools are experimental from the first release on.
* **work-packages:** the six shortcut tools are removed; use list_work_packages with overdue_only, due_within_days, unassigned_only, created_within_days, priority_ids or percentage_done_min, and sort_by.
* **projects:** add_subproject, get_subprojects and the status parameter of create_project / update_project are removed; use create_project (parent_id) and list_projects(parent_id).
* **memberships:** list_project_members, list_user_projects and the role_id parameter are removed; use list_memberships and role_ids.
* **tools:** the schema of these parameters changes from string to array; the old string form is still accepted.
* **tools:** a failing tool now returns an MCP error result (isError: true) whose text starts with a category, instead of a normal result starting with "❌".

### Features

* **attachments:** add work package attachment tools ([a0d46cb](https://github.com/LS-Instruments/op-mcp/commit/a0d46cbd521ad8d38572036315fc4619122fab86)), closes [#13](https://github.com/LS-Instruments/op-mcp/issues/13)
* **cli:** installable op-mcp package with one command for every transport ([443136b](https://github.com/LS-Instruments/op-mcp/commit/443136b26c172148321485921924e81628191b66)), closes [#48](https://github.com/LS-Instruments/op-mcp/issues/48)
* **compat:** detect available endpoints from /api/v3/spec.json ([16ab88e](https://github.com/LS-Instruments/op-mcp/commit/16ab88e06d2c875b5a0225482152114ce1e663c9)), closes [#75](https://github.com/LS-Instruments/op-mcp/issues/75)
* **compat:** detect the OpenProject version; clear errors for too-old servers ([e97f16a](https://github.com/LS-Instruments/op-mcp/commit/e97f16a44e170cb568f7dc71d872c5b54a3181fa)), closes [#30](https://github.com/LS-Instruments/op-mcp/issues/30)
* **compat:** explain missing sprints when the version is hidden ([487f3e0](https://github.com/LS-Instruments/op-mcp/commit/487f3e07a5ca8f6f58f33b3635a1965ce22e8660)), closes [#30](https://github.com/LS-Instruments/op-mcp/issues/30)
* **connection:** show the connected user's ID in check_permissions ([2c4689a](https://github.com/LS-Instruments/op-mcp/commit/2c4689a1dcb4e776cc8d8406a417be80581a030b)), closes [#118](https://github.com/LS-Instruments/op-mcp/issues/118)
* **memberships:** one membership list tool that shows membership IDs; role_ids only ([#141](https://github.com/LS-Instruments/op-mcp/issues/141)) ([b81eeb8](https://github.com/LS-Instruments/op-mcp/commit/b81eeb8cdb0b5d03134193fd1578f8ef60f22146))
* **projects:** drop add_subproject and get_subprojects; no project status parameter ([#144](https://github.com/LS-Instruments/op-mcp/issues/144)) ([2a2d042](https://github.com/LS-Instruments/op-mcp/commit/2a2d04297b1b80dd0ba967e1b89454e9f16b014b))
* **reports:** one weekly report tool, markdown only, experimental ([#146](https://github.com/LS-Instruments/op-mcp/issues/146)) ([8dca1b2](https://github.com/LS-Instruments/op-mcp/commit/8dca1b224e9f864eab9a7cb6a3dde63e573d6b73))
* **sprints:** add read-only sprint & backlog tools ([136cbcd](https://github.com/LS-Instruments/op-mcp/commit/136cbcdfa88ea66a1d3db75c4f600f3b43ea7aac)), closes [#16](https://github.com/LS-Instruments/op-mcp/issues/16)
* **time_entries:** allow create_time_entry to log time for another user (user_id) ([6f93b22](https://github.com/LS-Instruments/op-mcp/commit/6f93b2244295714866a8f37e289b6c3fab554f08))
* **tools:** ID-set filters are integer arrays, not comma strings ([#145](https://github.com/LS-Instruments/op-mcp/issues/145)) ([598d91e](https://github.com/LS-Instruments/op-mcp/commit/598d91e0edc3b6272b1d38d665f57db9b3eab77f))
* **work_packages:** add schedule_manually to update_work_package ([da9efc0](https://github.com/LS-Instruments/op-mcp/commit/da9efc00e1d50ab204de1ee8ae8bc9f35fca1194))
* **work_packages:** move a work package to another project; readable API errors ([3758bda](https://github.com/LS-Instruments/op-mcp/commit/3758bda9861ae2166faf56c570ff56f05c8c6187)), closes [#18](https://github.com/LS-Instruments/op-mcp/issues/18)
* **work_packages:** note that previewed status transitions start from the saved status ([d116108](https://github.com/LS-Instruments/op-mcp/commit/d11610853a88a63eb4eb03cba76f240f6dc518a7))
* **work_packages:** register get_work_package tool ([de5867f](https://github.com/LS-Instruments/op-mcp/commit/de5867fb4598d900adcc73523a31b1115c46ba3c)), closes [#5](https://github.com/LS-Instruments/op-mcp/issues/5)
* **work_packages:** show allowed values and report unrequested changes ([a3fedbd](https://github.com/LS-Instruments/op-mcp/commit/a3fedbd15a7526d8d8b58ca0929bbdc6e10c07e3)), closes [#19](https://github.com/LS-Instruments/op-mcp/issues/19)
* **work_packages:** support custom fields on create and update ([ba31e5b](https://github.com/LS-Instruments/op-mcp/commit/ba31e5b12b65b0422355911ec7c34401440f2a94)), closes [#14](https://github.com/LS-Instruments/op-mcp/issues/14)
* **work-packages:** one list tool: the six shortcut lists become list_work_packages options ([#140](https://github.com/LS-Instruments/op-mcp/issues/140)) ([a1b8bc9](https://github.com/LS-Instruments/op-mcp/commit/a1b8bc9b37645cf8b2a8f2f8fc649a4c5e41f924))
* **work-packages:** update_work_package is the single write path; parent_id on create ([#142](https://github.com/LS-Instruments/op-mcp/issues/142)) ([dd4e026](https://github.com/LS-Instruments/op-mcp/commit/dd4e026642308872ad3719e8d080cafee808f327))


### Bug Fixes

* accept JSON-string args for wrapped tool inputs; flatten work-package tools ([c3dbeff](https://github.com/LS-Instruments/op-mcp/commit/c3dbeffb7672e4e9054418b7a3a195831cba41f3))
* **attachments:** expand ~ in save_path and file_path ([c67350f](https://github.com/LS-Instruments/op-mcp/commit/c67350fb713be4e7cda1bbd9439b3b221b5eb5d1)), closes [#117](https://github.com/LS-Instruments/op-mcp/issues/117)
* **auth:** enforce client keys on the server object, whoever runs it ([#133](https://github.com/LS-Instruments/op-mcp/issues/133)) ([2e4fa19](https://github.com/LS-Instruments/op-mcp/commit/2e4fa196b3d3de985865afa2ab7870ed9e58245d))
* **auth:** keep FastMCP's own auth, accept either key header, read keys from .env (review of [#133](https://github.com/LS-Instruments/op-mcp/issues/133)) ([65f7383](https://github.com/LS-Instruments/op-mcp/commit/65f738365b32682dd220e854bb767a239e5311e2))
* **client:** never guess lockVersion; retry once on 409 conflicts ([69ec5a9](https://github.com/LS-Instruments/op-mcp/commit/69ec5a96891dd7e9f4f2790746401f9497b56cc9)), closes [#25](https://github.com/LS-Instruments/op-mcp/issues/25)
* **cli:** point merged tests and the remaining docs at openproject_mcp ([52d746d](https://github.com/LS-Instruments/op-mcp/commit/52d746d034c8dbb0c3f1883c98f3c2e50399ff3c))
* **cli:** read exactly one settings file; readable startup errors (review of [#48](https://github.com/LS-Instruments/op-mcp/issues/48)) ([3e1e8c2](https://github.com/LS-Instruments/op-mcp/commit/3e1e8c2e8ac56126b72d34aa25e3e0161a73fe72))
* **compat:** set and show a work package's version on OpenProject 17.9 ([#161](https://github.com/LS-Instruments/op-mcp/issues/161)) ([0fdded1](https://github.com/LS-Instruments/op-mcp/commit/0fdded160566dbdf7c13d28fe2869e3c89b77695))
* **compat:** time entries per work package on OpenProject 14/15; real activity list ([2c79ff2](https://github.com/LS-Instruments/op-mcp/commit/2c79ff25f70181e18ab234e1fb59fba7bb196de9)), closes [#22](https://github.com/LS-Instruments/op-mcp/issues/22)
* **docker:** proxy-proof healthcheck, no ignored files in the image (review of [#49](https://github.com/LS-Instruments/op-mcp/issues/49)) ([155f590](https://github.com/LS-Instruments/op-mcp/commit/155f59065a2af198fee84319657234bbaf3efd6b))
* **docker:** repair stdio entrypoint and add missing runtime deps ([58469d1](https://github.com/LS-Instruments/op-mcp/commit/58469d191c38ccb5e23b7451cdab6b3872abf406)), closes [#15](https://github.com/LS-Instruments/op-mcp/issues/15)
* **formatting:** show unassigned work packages as "Unassigned", not "Unknown" ([2c25c82](https://github.com/LS-Instruments/op-mcp/commit/2c25c82511114a8022376ec125592a287fcc5c9b)), closes [#77](https://github.com/LS-Instruments/op-mcp/issues/77)
* **lint:** keep the tool order and the nullable-type checks (review of [#46](https://github.com/LS-Instruments/op-mcp/issues/46)) ([3cd9eb2](https://github.com/LS-Instruments/op-mcp/commit/3cd9eb2639237c73063e6d0af0e4bc967a560027))
* list users, memberships, time entries and relations past the first page ([b44234e](https://github.com/LS-Instruments/op-mcp/commit/b44234edc207f6a456dbd5156c1959bc635841e5))
* **paging:** translate item offsets to OpenProject page numbers ([7ec429a](https://github.com/LS-Instruments/op-mcp/commit/7ec429aea40952ac0b9923a13c3ab047db6226d5))
* **projects:** list every project, report the real total, show identifiers ([240dcef](https://github.com/LS-Instruments/op-mcp/commit/240dcefd48970d7a1830c99dccafcf21400c679d)), closes [#17](https://github.com/LS-Instruments/op-mcp/issues/17)
* **release:** draft until published, recovery on the tag, no superseded runs (review of [#51](https://github.com/LS-Instruments/op-mcp/issues/51)) ([79b634b](https://github.com/LS-Instruments/op-mcp/commit/79b634b521aa63a5f2c7a4f35bd69901454de8d6))
* **release:** only a tag push publishes; ship the checked image (review of [#50](https://github.com/LS-Instruments/op-mcp/issues/50)) ([47f2ae7](https://github.com/LS-Instruments/op-mcp/commit/47f2ae71a7819bea885a9cfd14e03997b359e325))
* **reports:** include the whole last day of the report range ([2de648e](https://github.com/LS-Instruments/op-mcp/commit/2de648e0b25bb61ede2b8398c2ddae8aea4cf309)), closes [#90](https://github.com/LS-Instruments/op-mcp/issues/90)
* **reports:** parse ISO-8601 time-entry hours in the weekly report ([ce756fb](https://github.com/LS-Instruments/op-mcp/commit/ce756fbac44a35d98be553802394b455a352e2fd)), closes [#87](https://github.com/LS-Instruments/op-mcp/issues/87)
* **reports:** read status, type, assignee and activity from _links too ([7a647c5](https://github.com/LS-Instruments/op-mcp/commit/7a647c54626af7df89e9d6b044e442afcc5ee124)), closes [#89](https://github.com/LS-Instruments/op-mcp/issues/89)
* **reports:** show "ETA: TBD", not "ETA: None", for undated work ([4afeaa3](https://github.com/LS-Instruments/op-mcp/commit/4afeaa3b7e5952521b76697c25e170f69f587c1b)), closes [#91](https://github.com/LS-Instruments/op-mcp/issues/91)
* **security:** attachment tools can't reach the server's files over HTTP/SSE ([#137](https://github.com/LS-Instruments/op-mcp/issues/137)) ([c678d48](https://github.com/LS-Instruments/op-mcp/commit/c678d4891708793ef046c5089de6c6dbc50a3c0a))
* **security:** no layout leaks, no writes through hard links (review of [#137](https://github.com/LS-Instruments/op-mcp/issues/137)) ([7217fd1](https://github.com/LS-Instruments/op-mcp/commit/7217fd11ddcc125639351a0acc436a2b843ca546))
* **server:** keep optional parameters' type and description on Python 3.10 ([f84e9bc](https://github.com/LS-Instruments/op-mcp/commit/f84e9bc59bd742c7b1b770e6aed1b38fd99d3cde))
* **tests:** smoke test referenced a non-existent get_work_package tool ([0228407](https://github.com/LS-Instruments/op-mcp/commit/022840790827a88136d7194f71d3a9a75501d5b4))
* **time_entries:** make list_time_entries work against OpenProject 17 ([c3c8d30](https://github.com/LS-Instruments/op-mcp/commit/c3c8d303a40f5e04c80814f11ed626f6ee996cfc)), closes [#12](https://github.com/LS-Instruments/op-mcp/issues/12)
* **time-entries:** show hours as a number after create and update ([d31b542](https://github.com/LS-Instruments/op-mcp/commit/d31b542f2ff20cd6bfbf0beb4147831302816dd4)), closes [#94](https://github.com/LS-Instruments/op-mcp/issues/94)
* **tools:** arguments a tool's schema rejects are 'Invalid input' too ([5f7ba3d](https://github.com/LS-Instruments/op-mcp/commit/5f7ba3d45f5bc53c3b71eb016934686d9556bc89))
* **tools:** arguments a tool's schema rejects are 'Invalid input' too (part of [#148](https://github.com/LS-Instruments/op-mcp/issues/148)) ([c765b01](https://github.com/LS-Instruments/op-mcp/commit/c765b01633ccbeb60f1d29c818a7801ec0b3f2b0))
* **tools:** categorise local file errors; drop stale test notes (review of [#139](https://github.com/LS-Instruments/op-mcp/issues/139)) ([a9a2b1b](https://github.com/LS-Instruments/op-mcp/commit/a9a2b1b7ed3455b10234594e169e8415c49140aa))
* **tools:** descriptions that matched the code less than they claimed (review of [#148](https://github.com/LS-Instruments/op-mcp/issues/148)) ([a1b939d](https://github.com/LS-Instruments/op-mcp/commit/a1b939d8d904cb249bdca3278d15046ee8af06d3))
* **tools:** no accidental outputSchema on the tools ([#147](https://github.com/LS-Instruments/op-mcp/issues/147)) ([f287eb0](https://github.com/LS-Instruments/op-mcp/commit/f287eb05e242854c70494e37d95e360cbb594d85))
* **versions:** send create_version's due_date as endDate ([c630564](https://github.com/LS-Instruments/op-mcp/commit/c63056485f45a965ecff684754d842dd61f26d71)), closes [#88](https://github.com/LS-Instruments/op-mcp/issues/88)
* **weekly_reports:** load every work package; drop a relations fetch that never worked ([ab13580](https://github.com/LS-Instruments/op-mcp/commit/ab13580ab27163dc32b97fb5e1442f47968fe7ab))
* **work_packages:** gracefully handle read-only percentage_done; add smoke + retry tests ([5151486](https://github.com/LS-Instruments/op-mcp/commit/5151486d44f2c65870676208a5d98083b3232d8a))
* **work-packages:** check both percentage bounds against 0-100 ([8341120](https://github.com/LS-Instruments/op-mcp/commit/8341120902a657b14b2f2b74a837b07af2a35ada)), closes [#92](https://github.com/LS-Instruments/op-mcp/issues/92)
* **work-packages:** create_work_package's status_id is applied ([#143](https://github.com/LS-Instruments/op-mcp/issues/143)) ([3a46178](https://github.com/LS-Instruments/op-mcp/commit/3a46178df532459279e29a4b305037c4c8f3c680))
* **work-packages:** overdue means due before today; open-ended date ranges ([9d2e2c6](https://github.com/LS-Instruments/op-mcp/commit/9d2e2c65c2c7493d3a2a08290f127aeee772a2b3)), closes [#95](https://github.com/LS-Instruments/op-mcp/issues/95)
* **work-packages:** say when the overdue and due-soon lists are cut ([6555614](https://github.com/LS-Instruments/op-mcp/commit/655561486dfb76ddc8a4ecd3d25af7a22099c22a)), closes [#121](https://github.com/LS-Instruments/op-mcp/issues/121)
* **work-packages:** show activity change details as text ([a36ecbd](https://github.com/LS-Instruments/op-mcp/commit/a36ecbd9823fb37c44ec747105d73326fb1a0596)), closes [#93](https://github.com/LS-Instruments/op-mcp/issues/93)
* **work-packages:** sort the shortcut lists on the server, before paging ([242f4b9](https://github.com/LS-Instruments/op-mcp/commit/242f4b90bee99f7f9304723463765e0286fb1c4e)), closes [#124](https://github.com/LS-Instruments/op-mcp/issues/124)


### Security

* **http:** enforce API-key auth on the HTTP and SSE transports ([5e472ed](https://github.com/LS-Instruments/op-mcp/commit/5e472edaa7c262fdd8f7d8cd7a46229156f42899)), closes [#24](https://github.com/LS-Instruments/op-mcp/issues/24)


### Packaging

* cap fastmcp&lt;3 (code targets the 2.x tool API) ([e528c3f](https://github.com/LS-Instruments/op-mcp/commit/e528c3f443736228f048acfa02a7922adcee4058))
* **docker:** multi-stage, non-root image with a healthcheck ([#49](https://github.com/LS-Instruments/op-mcp/issues/49)) ([4da838b](https://github.com/LS-Instruments/op-mcp/commit/4da838bdf4618e40dc5238f0c8df031c644eb987))


### Documentation

* **readme:** first public release: what's supported, no "early-stage" warning ([#52](https://github.com/LS-Instruments/op-mcp/issues/52)) ([c046ad8](https://github.com/LS-Instruments/op-mcp/commit/c046ad8c7e7d808849c0a924bd12e4643d4f41bf))


### Refactoring

* **tools:** report failures as MCP errors with a category ([#139](https://github.com/LS-Instruments/op-mcp/issues/139)) ([96e727a](https://github.com/LS-Instruments/op-mcp/commit/96e727a3450147c13f04c2a28bd75ef57e7ee4d7))
