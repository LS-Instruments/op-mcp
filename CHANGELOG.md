# Changelog

## [2.3.0](https://github.com/LS-Instruments/op-mcp/compare/v2.2.0...v2.3.0) (2027-01-01)

### In short

- **Meetings:** list and read them, create them, fill their agendas, invite people and record outcomes.
- **Notifications, saved views and watchers.**
- **Work packages:** correct a comment, find custom fields and their values by name, and list the linked files (SharePoint, OneDrive, Nextcloud).
- **Attachments:** send and fetch a small file by its content.
- **Attachments on Windows:** a name with a colon is refused, and with `OP_MCP_FILES_DIR` set, so is a path on another computer.

op-mcp has 88 tools now; 2.2.0 had 66.

### For HTTP servers: some answers changed

From the newer MCP library ([#691](https://github.com/LS-Instruments/op-mcp/issues/691), [#701](https://github.com/LS-Instruments/op-mcp/issues/701)):

- `DELETE /mcp` still answers 405, now with "Method Not Allowed" and the header `Allow: POST`; before, the text also said that session termination isn't supported, and there was no `Allow` header.
- A body that isn't JSON-RPC gets code -32600 instead of -32602, the text for a body that isn't JSON is shorter, and `initialize` also lists `extensions` among the capabilities.


### Features

* **attachments:** send and fetch a small file by its content ([c0f9182](https://github.com/LS-Instruments/op-mcp/commit/c0f9182ad37a825552cd729e639d1d029345503b))
* **file-links:** list the files linked to a work package ([ddc5ac9](https://github.com/LS-Instruments/op-mcp/commit/ddc5ac90759cd79df99967d82ea5dc5cfdf87296))
* **meetings:** create meetings, fill their agendas and record outcomes ([#661](https://github.com/LS-Instruments/op-mcp/issues/661)) ([4267e20](https://github.com/LS-Instruments/op-mcp/commit/4267e20c3114d87224578eff8d587201a25357af))
* **meetings:** keep every participant, and say what a series allows ([#661](https://github.com/LS-Instruments/op-mcp/issues/661)) ([f8d367e](https://github.com/LS-Instruments/op-mcp/commit/f8d367eb161c2eb1041d593107193540688fcfda))
* **meetings:** list meetings and read one with its agenda and outcomes ([f7d9a1f](https://github.com/LS-Instruments/op-mcp/commit/f7d9a1f20575cd035e7868c6d6f468d58e023de6))
* **meetings:** read meetings, agendas and outcomes in the client ([ee14e1c](https://github.com/LS-Instruments/op-mcp/commit/ee14e1c6f458343fb5f76d996a244ad5471a373e))
* **meetings:** say what the writing tools do, and test them ([#661](https://github.com/LS-Instruments/op-mcp/issues/661)) ([f4626cf](https://github.com/LS-Instruments/op-mcp/commit/f4626cfd9f4921344f0a49f4b7cb11298cfe887f))
* **notifications:** list notifications and mark them read or unread ([a40dede](https://github.com/LS-Instruments/op-mcp/commit/a40dede7378472f5e6b516b6dd111db9ae2f3c7f))
* **queries:** list and run the views people saved ([620c88a](https://github.com/LS-Instruments/op-mcp/commit/620c88a9025cfb7508fed84d47a5ca14242d4fb7))
* **server:** open the instructions with what op-mcp can do ([fdcc066](https://github.com/LS-Instruments/op-mcp/commit/fdcc066d34afc9a8e6045391567875340c5a8f60))
* **watchers:** list, add and remove a work package's watchers ([031b0f0](https://github.com/LS-Instruments/op-mcp/commit/031b0f0db61fcf8b2a17f6f580dfb0ccb36f4e3b))
* **work-packages:** edit a work package's comment ([2874e44](https://github.com/LS-Instruments/op-mcp/commit/2874e4438557edcaaf884b62619ff7ee7d56a772))
* **work-packages:** find a custom field's allowed value by its name ([b74470b](https://github.com/LS-Instruments/op-mcp/commit/b74470b46a6f4d7c3c45f5dc9c3763a2a4fc2ea0))
* **work-packages:** list the custom fields of a type in a project ([1658bac](https://github.com/LS-Instruments/op-mcp/commit/1658bac3c5a56b129bf03478b72e554bc14948ae))


### Bug Fixes

* **file-links:** keep the states' names apart from op-mcp's error categories ([62f04a6](https://github.com/LS-Instruments/op-mcp/commit/62f04a638fff8a2806e78a7f207062c894c34e2d))
* **file-links:** read the linked files whole and page them here ([65b3233](https://github.com/LS-Instruments/op-mcp/commit/65b323356b22ff11404110e430561b975ac3da82))
* **meetings:** describe every optional parameter of the writing tools ([#661](https://github.com/LS-Instruments/op-mcp/issues/661)) ([354a9f1](https://github.com/LS-Instruments/op-mcp/commit/354a9f1cab5010bd4fa33a0500470d688214c9a4))
* **meetings:** tell the backlog from the agenda on every version ([d8280c3](https://github.com/LS-Instruments/op-mcp/commit/d8280c37a7c57e33b639efb0fd7f42ab6a00a78c))
* name the characters Windows can't store in a folder's name too ([b60293d](https://github.com/LS-Instruments/op-mcp/commit/b60293d178d8bbad6e9cc30322572df4c2f2cabe))
* **notifications:** read marked notifications back in full, and say what paging skips ([d22e735](https://github.com/LS-Instruments/op-mcp/commit/d22e7353fe6a3768a5e9c31772710ed723cf9955))
* **queries:** page the list and say truly what a query in manual order can give ([02724a4](https://github.com/LS-Instruments/op-mcp/commit/02724a4739ce6a45641275e4a55d3cdcde46ea95))
* say how to save an attachment whose name Windows can't store ([f3f7772](https://github.com/LS-Instruments/op-mcp/commit/f3f77721950a068f0079e174f792e3d7280cd0de))
* say what is wrong with an attachment path on Windows too ([19e3633](https://github.com/LS-Instruments/op-mcp/commit/19e36339b2276cb1335d93e9d527e29b3786dfdc))
* **watchers:** say where to find the right user, and that locked ones can't be added ([e537bde](https://github.com/LS-Instruments/op-mcp/commit/e537bde58d2a1621f6f7d7b18be9ca21bda79a05))
* **work-packages:** give a comment's old text when an edit may have gone through ([cbd9127](https://github.com/LS-Instruments/op-mcp/commit/cbd91279ec3b35346d16e8bacc6ab7b532bb5f39))
* **work-packages:** keep a comment's line breaks in the activity list's text ([42a6ac7](https://github.com/LS-Instruments/op-mcp/commit/42a6ac7500c36016c3dbbde0f0551d4d9557a473))
* **work-packages:** list the other custom fields when one's values are missing ([fb16747](https://github.com/LS-Instruments/op-mcp/commit/fb167477074819df53722f4838e76919ae9dbde2))
* **work-packages:** name a hierarchy field's allowed values by their path ([da2252a](https://github.com/LS-Instruments/op-mcp/commit/da2252a4d7f4c38b79f4c9bb99f543c2fd19d549))
* **work-packages:** say once that a comment's edit may have been applied ([ec86bbe](https://github.com/LS-Instruments/op-mcp/commit/ec86bbedba64dc7ca7476d078bdc896d3b65c22a))


### Security

* **attachments:** keep files in the directory their path names, on Windows ([f6e6f7d](https://github.com/LS-Instruments/op-mcp/commit/f6e6f7d56610616426180c445b6686c42b943fea))


### Packaging

* **deps:** bump astral-sh/uv from 0.11.24 to 0.14.0 ([1e1ae6b](https://github.com/LS-Instruments/op-mcp/commit/1e1ae6b3f946f851800cef83bd73e343b059cbbf))
* **deps:** bump httpx2 from 2.18.1 to 2.18.2 in the lock-refresh group ([7ea4b25](https://github.com/LS-Instruments/op-mcp/commit/7ea4b254405a4ab11ab9f413d09b4d6bf8e8b9f1))
* **deps:** bump the lock-refresh group across 1 directory with 32 updates ([919ac94](https://github.com/LS-Instruments/op-mcp/commit/919ac9471f504b2d8d482f1408c8a60171d0b72a))

## [2.2.0](https://github.com/LS-Instruments/op-mcp/compare/v2.1.0...v2.2.0) (2026-12-29)


### Features

* **budgets:** list a project's budgets and what was spent ([6f45b3b](https://github.com/LS-Instruments/op-mcp/commit/6f45b3b94cb6871561b22526052c5e9a687eee03))
* **projects:** archive a project and bring it back ([316c6b7](https://github.com/LS-Instruments/op-mcp/commit/316c6b7f30512adeb771c9428a37b5cb6c12a09e))
* **projects:** list the file storages a project uses ([883ff31](https://github.com/LS-Instruments/op-mcp/commit/883ff31344ec7fece6a5a6cb6164f3f24144bd02))


### Bug Fixes

* **deps:** hold caio below 1.0, so installs need no compiler ([2ab8870](https://github.com/LS-Instruments/op-mcp/commit/2ab887027f85f38d8e39cf1797280160aa5d343b))
* say that a copy without members can lose categories ([0baa0a8](https://github.com/LS-Instruments/op-mcp/commit/0baa0a8affd1b589f2941adf77597491e9ece72b))
* say that a copy without members can lose work packages ([5a86c84](https://github.com/LS-Instruments/op-mcp/commit/5a86c84dcc4fb32c9fb676b0ac374e93429580ee))
* write the start-up and log lines without emoji ([c56d277](https://github.com/LS-Instruments/op-mcp/commit/c56d277c87c5afa3f417f6977ebc7c733b5c2f23))


### Security

* **deps:** move the image to python:3.14.11-slim-trixie ([8d12572](https://github.com/LS-Instruments/op-mcp/commit/8d1257244a2dfcc835c85d2e2abdf15daf34b73b))


### Packaging

* lead PyPI's summary, the image label and the site description with the search terms ([caf752f](https://github.com/LS-Instruments/op-mcp/commit/caf752f3d792b0e6e5e0a83c3474f97aa06d95d3))

## [2.1.0](https://github.com/LS-Instruments/op-mcp/compare/v2.0.1...v2.1.0) (2026-12-13)


### Features

* **attachments:** publish an attachment's container and its kind ([cf8cb75](https://github.com/LS-Instruments/op-mcp/commit/cf8cb7587989efe7c1453f30fb82e5eb5f364b76))
* **attachments:** read a wiki page and attach files to it ([3474e98](https://github.com/LS-Instruments/op-mcp/commit/3474e98037b5ff93a1cd8fda95f3daacb8e5bc6c))
* **attachments:** say when a file isn't a finished upload ([989061b](https://github.com/LS-Instruments/op-mcp/commit/989061b84bad40d7fd714860c7e3151556e9ea07))
* **attachments:** say which work package or wiki page a file is on ([7669afc](https://github.com/LS-Instruments/op-mcp/commit/7669afcb214f0a6a8207eb26dc9274903475340f))
* **bundle:** the extension needs Claude Desktop 18.57950.2 or later ([#462](https://github.com/LS-Instruments/op-mcp/issues/462)) ([43e6d64](https://github.com/LS-Instruments/op-mcp/commit/43e6d6424ca977e2f3837a1710bde5a447a37eb7))
* **projects:** copy a project from a template with copy_project ([209aa48](https://github.com/LS-Instruments/op-mcp/commit/209aa486d66aae5f034a9c6756eef070c744cce6))
* **projects:** publish the project status and its explanation ([811b1c0](https://github.com/LS-Instruments/op-mcp/commit/811b1c0f2377eb9daf34fd3455077641109ec129))
* **relations:** list the work packages a relation can link to ([4b177f5](https://github.com/LS-Instruments/op-mcp/commit/4b177f5f3079b1e10a83e91808c3be29ed9e5919))
* **skill:** tell the user where to click when the connector can't do a step ([6807e0b](https://github.com/LS-Instruments/op-mcp/commit/6807e0bd028833c473aad31ec9b433cff449c24f))
* **time_entries:** filter time entries by project, and name each entry's project ([cb6811a](https://github.com/LS-Instruments/op-mcp/commit/cb6811a13c1eacd95e1c24b988ac8460cb548d3b))
* **versions:** get, update and delete a version, and its sharing ([699345c](https://github.com/LS-Instruments/op-mcp/commit/699345cca320aa45232ebe53dc2ac61e6b206937))
* **versions:** report the work packages a narrower sharing unlinks ([294ab19](https://github.com/LS-Instruments/op-mcp/commit/294ab1963af4f8740f66aea7e513e1d4ce65731a))
* **work_packages:** a move's answer names the custom fields it hid ([a47d44b](https://github.com/LS-Instruments/op-mcp/commit/a47d44bb31067e52800ef53cc1103660ca3325b7))
* **work_packages:** list a project's categories and file work packages under them ([78543f4](https://github.com/LS-Instruments/op-mcp/commit/78543f4d380df2b705acb9b275b9529ab33a4ff3))
* **work_packages:** publish whether a status is closed, and the parent's project-based ID ([f24b75c](https://github.com/LS-Instruments/op-mcp/commit/f24b75c8e8873e188fdd3df75833b86e107e9d78))


### Bug Fixes

* **attachments:** read a container's kind from a fixed table ([df91848](https://github.com/LS-Instruments/op-mcp/commit/df91848111bf87718390c7cfd4f3e82c1a414d92))
* **attachments:** say how to fix three path errors ([b3a755e](https://github.com/LS-Instruments/op-mcp/commit/b3a755e27c82b4db31239bc2246e4b0b8ad2bd72))
* **cli:** start without FastMCP's banner and its update check ([95b3b67](https://github.com/LS-Instruments/op-mcp/commit/95b3b67e25cd35511049429b979dccde158d64b7))
* **presentation:** quote a list value that could read as another entry ([345e863](https://github.com/LS-Instruments/op-mcp/commit/345e8637e183650ca3edb66fa2be013a448403f8))
* **presentation:** quote an allowed value's name on its Allowed line ([99f2d6e](https://github.com/LS-Instruments/op-mcp/commit/99f2d6e28485a82ec1bd014e464fdabf54cbc26a))
* **projects:** a copy request without a usable answer may have started the copy ([ad45c1b](https://github.com/LS-Instruments/op-mcp/commit/ad45c1bf946243b3b4e47c972e632e7ddc7c1b12))
* **projects:** name the copy permission as OpenProject 18 labels it ([47d1519](https://github.com/LS-Instruments/op-mcp/commit/47d15190e0ff5c073d929a66a35025fe374cbe64))
* **projects:** say that a copy without parent_id keeps the template's parent ([8797e2f](https://github.com/LS-Instruments/op-mcp/commit/8797e2f5bc81b6848c6edcbe9a1f4c9685acbdcf))
* **server:** the instructions fit Claude Code's 4,096-character limit ([aaec992](https://github.com/LS-Instruments/op-mcp/commit/aaec9928204542519684d447e0407c58ed9e1cb6))
* **server:** the instructions name what each line covers ([3b3242f](https://github.com/LS-Instruments/op-mcp/commit/3b3242f16ccdb1d70d1ee49f854f55d092508cbc))
* **skill:** a named delete or a full create waits for a separate yes ([7bc6c9e](https://github.com/LS-Instruments/op-mcp/commit/7bc6c9e03295ba8122adf29a4fdaf4e8336ec622))
* **skill:** moving a project under another parent can unlink versions ([3f760e6](https://github.com/LS-Instruments/op-mcp/commit/3f760e64524351b14f8d4775cb45f9e37e3c4ed0))
* **skill:** only words that waive the confirmation pre-approve ([e41f015](https://github.com/LS-Instruments/op-mcp/commit/e41f015b5cf1af79476e3cc71a78b78b5764e8fb))
* **test:** wire the custom field through 18's writable association ([6ce7bcb](https://github.com/LS-Instruments/op-mcp/commit/6ce7bcb717ad6dbf38e917c8d1ab228c0a6d9433))
* **users:** who may see a user's login includes those who may create users ([850cc9b](https://github.com/LS-Instruments/op-mcp/commit/850cc9b701ad256fd6e19be912a18b9649b36a48))
* **versions:** read the version's work packages in every project ([27d8e1b](https://github.com/LS-Instruments/op-mcp/commit/27d8e1b3c6f7672b4138a5f259f17d32ca1abd5e))
* **work_packages:** a missing work package or project is a plain check, not an assert ([7df7d53](https://github.com/LS-Instruments/op-mcp/commit/7df7d538121007c1aa0700badbb30856fd0f0199))
* **work_packages:** a type change removes custom field values, not hides them ([f612fa2](https://github.com/LS-Instruments/op-mcp/commit/f612fa2cf506b35bded9bd7ccbdc12251b264e98))
* **work_packages:** keep the statuses answer 5 minutes, and word an unknown closed-ness without a cause ([8ebdb8d](https://github.com/LS-Instruments/op-mcp/commit/8ebdb8d7fe5516be25292c0a86dedba13defb02b))


### Packaging

* the pitch as PyPI's summary, the image label and the extension's description ([#535](https://github.com/LS-Instruments/op-mcp/issues/535)) ([8c49067](https://github.com/LS-Instruments/op-mcp/commit/8c49067508d3d183d988617e8bdfbac45dcb8539))

## [2.0.1](https://github.com/LS-Instruments/op-mcp/compare/v2.0.0...v2.0.1) (2026-12-12)


### Bug Fixes

* **time_entries:** a refused entry for another user names both likely causes ([3556cbb](https://github.com/LS-Instruments/op-mcp/commit/3556cbb17e0b21872dcea646957fd4af711c3ecf))
* **work_packages:** a move to a project out of reach still previews ([661b2ce](https://github.com/LS-Instruments/op-mcp/commit/661b2ce895d138d48f30fbaad4d1f5ca90703966))
* **work_packages:** a move's allowed assignees are the proposed project's ([314b6d6](https://github.com/LS-Instruments/op-mcp/commit/314b6d60d30ad129c51836f6f1d9d5a1d046b63f))

## [2.0.0](https://github.com/LS-Instruments/op-mcp/compare/v1.1.0...v2.0.0) (2026-12-10)

Upgrading from 1.x: [docs/upgrading-to-2.md](docs/upgrading-to-2.md) lists every change a 1.x setup may notice.


### ⚠ BREAKING CHANGES

* **attachments:** download_attachment's error for a save_path ending in "/" that names a missing directory outside OP_MCP_FILES_DIR starts with "Access denied" instead of "Not found".
* **attachments:** upload_attachment's error for a file_path that is a directory or another file that isn't a regular one starts with "Invalid input" instead of "Not found".
* **attachments:** download_attachment refuses a max_inline_chars below 1 with "Invalid input", with or without save_path; 1.x accepted it, returning only the cut note for 0 and the file without its last characters for a negative value.
* **settings:** an OPENPROJECT_URL with a user name or password, which op-mcp accepted at start-up (every call then failed), now stops the server at start-up. Remove them; the API key is op-mcp's only OpenProject credential.
* **attachments:** download_attachment refuses, with "Internal error", a redirect to OpenProject's own origin that puts credentials in the URL (https://user:password@...); 1.x followed it. The API key goes only to hops on OpenProject's origin (same scheme, host and port as OPENPROJECT_URL) before the download first leaves it, never to a later hop, even one back on that origin.
* **tools:** an update tool whose success answer from OpenProject holds no item (an empty body, or no ID) now fails with "Internal error: OpenProject may have updated ..., but its answer was empty/has no ID. <check> before retrying." 1.x reported it as a success with no ID or empty fields.
* **tools:** a create whose success answer holds no created item (an empty body, or no ID) fails with "Internal error", saying the item may have been created and how to look for it before retrying. 1.x reported it as created with no ID ("Work package #None created successfully!"). docs/versioning.md lists turning a success into an error as breaking.
* **transport:** an empty success answer to one of OpenProject's forms fails with "Internal error" naming OPENPROJECT_URL. 1.x read it as an empty form: get_work_package_allowed_values reported no allowed values, list_time_entry_activities failed with "Unavailable", and create_work_package created the work package without the form. docs/versioning.md lists turning a success into an error, and changing an error's category, as breaking.
* **attachments:** download_attachment fails with "Internal error" when its content redirect ends on a web page and the attachment isn't HTML; 1.x returned the page as the file's content. The API key is now sent on redirects to OpenProject's own origin (same scheme, host and port as OPENPROJECT_URL), and still never to another.
* **transport:** a read (GET) whose answer from the configured address is a success status with an empty body fails with "Internal error" naming OPENPROJECT_URL. 1.x read such an answer as an empty result, so test_connection could report success and a read could succeed with nothing in it. Writes and deletes still accept an empty answer.
* **users:** check_permissions reports a failed request with the category of its cause (Access denied, Not found, Internal error, Connection failed, ...), like every other tool. 1.x reported every failure as "OpenProject error: OpenProject returned no information about this API key".
* **transport:** a call whose answer from the configured address is a success status with a body that isn't a JSON object (an HTML page, for example) fails with "Internal error" naming OPENPROJECT_URL. 1.x read such an answer as an empty result, so a read could succeed with nothing in it.
* **settings:** OPENPROJECT_URL is cut before the first path segment named projects, work_packages, my, admin or api, and its query and fragment are dropped. 1.x used such an address as given, so an OpenProject installed under a sub-path with one of those names can't be used from 2.0.0. An address without a scheme gets https:// instead of being refused, and one with a space in its host stops the server.
* **work-packages:** add_work_package_comment(internal=True) now fails with "Unavailable:" on OpenProject 15.x and 16.0.x, and posts nothing, instead of posting a public comment and reporting it as internal.
* **settings:** the settings file (--env-file, or .env in the current directory) sets op-mcp's own settings only; op-mcp no longer copies it into the process environment, for the op-mcp command or the openproject_mcp.server:mcp entry point. Variables for other programs in it stop applying: SSL_CERT_FILE or SSL_CERT_DIR (a company CA bundle for TLS to OpenProject), FORWARDED_ALLOW_IPS (uvicorn), and FASTMCP_* in an --env-file. Set them in the environment; op-mcp logs a warning naming any it finds in the file. FastMCP still reads FASTMCP_* from .env in the current directory itself.
* **settings:** invalid settings stop op-mcp at start-up, on every transport (stdio included), and make the entry point openproject_mcp.server:mcp raise ConfigurationError when first used, with one line naming each variable: an MCP_API_KEYS entry that is not key:Name (it used to be skipped); an MCP_ALLOW_UNAUTHENTICATED other than exactly 1, 0 or empty (true or yes used to mean "off"); an OPENPROJECT_PROXY that is not http(s)://host[:port] (//host:port used to reach the proxy); an MCP_HTTP_HOST or --host with a scheme, path or port, or an MCP_HTTP_PORT or --port outside 0-65535 (over stdio and for the entry point these used to be ignored); an OP_MCP_FILES_DIR that is not an existing directory (each file call used to fail; a relative one is now resolved against the directory op-mcp starts in, not at each call). Setting names are matched exactly, in upper case: lower- or mixed-case OPENPROJECT_URL, OPENPROJECT_API_KEY, OPENPROJECT_PROXY and LOG_LEVEL used to work and are now ignored.
* **http:** `op-mcp --transport http` listens on 127.0.0.1 by default (was 0.0.0.0); to serve other machines set MCP_HTTP_HOST=0.0.0.0 or --host. Listening on any address other than loopback (127.0.0.0/8, ::1, localhost), the Docker image included, it refuses to start unless the new setting MCP_ALLOWED_HOSTS lists the host names clients use (e.g. MCP_ALLOWED_HOSTS=mcp.example.com; names, IP addresses, *.example.com, or * for any Host), and a malformed MCP_ALLOWED_HOSTS stops it on any address. Every request, /health included, is checked before the client key: a Host that is not localhost, 127.0.0.1, ::1, the address the request arrived on or a listed name gets 421 Misdirected Request, and an Origin that is neither the request's own nor loopback to loopback gets 403 Forbidden Origin (under *, any Origin on a name only * admits). FASTMCP_HTTP_HOST_ORIGIN_PROTECTION, FASTMCP_HTTP_ALLOWED_HOSTS and FASTMCP_HTTP_ALLOWED_ORIGINS have no effect on op-mcp.
* **http:** the HTTP transport is stateless. op-mcp --transport http and the Docker image no longer assign an Mcp-Session-Id; GET /mcp (the server-to-client event stream) answers 405 even without a client key, and DELETE /mcp answers 405; the MCP SDK's 30-minute idle-session lifetime and 10,000-session cap no longer apply. MCP clients need no change: sessions are optional in 2025-11-25 and gone in 2026-07-28. FASTMCP_STATELESS_HTTP no longer has any effect on op-mcp.
* **errors:** failures that are not the caller's fault now start with "Internal error:" instead of "Invalid input:". That covers a result that can't be built from OpenProject's response (a result model that can't hold a value, ADR 0003), a link in OpenProject's response op-mcp can't follow (get_work_package_allowed_values), a malformed value OpenProject sent (an ID or a duration op-mcp can't parse), and any other ValueError raised inside op-mcp. Errors for arguments the schema rejects, for values op-mcp checks (such as percentage_done_min greater than percentage_done_max), and for OpenProject's 400 and 422 answers still start with "Invalid input:".
* **cli:** the SSE transport is removed: `op-mcp --transport sse` now exits with an error. Use `--transport http` and connect clients to http://<host>:<port>/mcp. Running op-mcp through `fastmcp run`, on FastMCP Cloud or through `mcp.http_app()` is no longer documented or supported; use `op-mcp --transport http`, the Docker image, or the entry point `openproject_mcp.server:mcp`.
* **deps:** FASTMCP_SERVER_AUTH is no longer supported (fastmcp 4 does not read it; #281 removes the rest). If it is set without MCP_API_KEYS, op-mcp refuses to start over HTTP or SSE, and a server run another way rejects every request, even with MCP_ALLOW_UNAUTHENTICATED=1. Set MCP_API_KEYS instead.


### Features

* **attachments:** structured output for the attachments tools ([020006b](https://github.com/LS-Instruments/op-mcp/commit/020006bb3467947e7bd72983fa236fe9b853e11a))
* **cli:** remove the SSE transport; document one embedding entry point ([#281](https://github.com/LS-Instruments/op-mcp/issues/281)) ([b79f698](https://github.com/LS-Instruments/op-mcp/commit/b79f698d893ab8f30521b7c4ba570a2d8176faaa))
* **compat:** support OpenProject 15-18; 14 drops out ([#269](https://github.com/LS-Instruments/op-mcp/issues/269)) ([7001937](https://github.com/LS-Instruments/op-mcp/commit/7001937d6461e59db4ffeba407b95cfb36664fa4))
* **compat:** use the /workspaces endpoints on OpenProject 17+ ([#270](https://github.com/LS-Instruments/op-mcp/issues/270)) ([7e3015d](https://github.com/LS-Instruments/op-mcp/commit/7e3015df8ef7ce2f548d07a71bd2487824815a32))
* **connection:** structured output for the connection tools ([b37c701](https://github.com/LS-Instruments/op-mcp/commit/b37c7017823c5ab9a9e93957e30103c6e75e4a78))
* **dist:** op-mcp as a Claude Desktop and Cowork extension, an MCP Bundle ([#203](https://github.com/LS-Instruments/op-mcp/issues/203)) ([f4f53e7](https://github.com/LS-Instruments/op-mcp/commit/f4f53e7a9e097023136fa39fb918930dbd9d145c))
* **dist:** print the address an organisation's bundle fills in ([#203](https://github.com/LS-Instruments/op-mcp/issues/203)) ([3055b64](https://github.com/LS-Instruments/op-mcp/commit/3055b64dbb70f1df5ffca2a9b8c08d8fa669a169))
* **errors:** report internal faults as "Internal error", not "Invalid input" ([#275](https://github.com/LS-Instruments/op-mcp/issues/275)) ([31e625c](https://github.com/LS-Instruments/op-mcp/commit/31e625c17d9a775c14c59721e9be3d83dfe985d8))
* **hierarchy:** structured output for list_work_package_children ([31d302b](https://github.com/LS-Instruments/op-mcp/commit/31d302b8e1b8bbb7bdb93c6b689c8b45bef1beed))
* **http:** check Host and Origin, and listen on 127.0.0.1 by default ([#280](https://github.com/LS-Instruments/op-mcp/issues/280)) ([5d2c75f](https://github.com/LS-Instruments/op-mcp/commit/5d2c75f9aabc9c1b5fc723dbbafc168965e41355))
* **http:** serve HTTP statelessly ([#280](https://github.com/LS-Instruments/op-mcp/issues/280)) ([8803b1c](https://github.com/LS-Instruments/op-mcp/commit/8803b1cf10ef204a91e6ea010bb839e288d03d04))
* **memberships:** structured output for the membership tools ([fdeca57](https://github.com/LS-Instruments/op-mcp/commit/fdeca57f06f0922e6f4854782a92586d3aaf8ef4))
* **news:** structured output for the news tools ([#319](https://github.com/LS-Instruments/op-mcp/issues/319)) ([66d43f4](https://github.com/LS-Instruments/op-mcp/commit/66d43f47a09c7f081179b6bcf2143544a9737c48))
* **projects:** report portfolios and programs as such ([#270](https://github.com/LS-Instruments/op-mcp/issues/270)) ([2c5223f](https://github.com/LS-Instruments/op-mcp/commit/2c5223f90ac2a337d438f170248e078e4c326ad1))
* **projects:** structured output for the project tools ([03860d4](https://github.com/LS-Instruments/op-mcp/commit/03860d48b0fc2737ad374cddad648386ae6aa467))
* **relations:** structured output for the relation tools ([5c6b460](https://github.com/LS-Instruments/op-mcp/commit/5c6b4602e052c584157da885ceedaac7e7166da0))
* **settings:** read OPENPROJECT_URL as users paste it, and log the address used ([#203](https://github.com/LS-Instruments/op-mcp/issues/203)) ([f116d58](https://github.com/LS-Instruments/op-mcp/commit/f116d58009e38f55eafa3362318d832462b0369f))
* **settings:** refuse invalid settings at start-up, on every transport ([#279](https://github.com/LS-Instruments/op-mcp/issues/279)) ([9ab84ce](https://github.com/LS-Instruments/op-mcp/commit/9ab84ce2a82f26484e0e82cbd809a5011d0de7b8))
* **settings:** the settings file sets op-mcp's settings only ([#279](https://github.com/LS-Instruments/op-mcp/issues/279)) ([c4d4812](https://github.com/LS-Instruments/op-mcp/commit/c4d48120df8ab26a48ae52ae5eec31f51daf6782))
* **sprints:** structured output for the sprint tools ([0d1ad0d](https://github.com/LS-Instruments/op-mcp/commit/0d1ad0d243d6c1384819e8341e4ab7a5df07f6b0))
* **time_entries:** structured output for the time-entries tools ([bafe3dc](https://github.com/LS-Instruments/op-mcp/commit/bafe3dc42ab158718a585bd3cca0aea1694e2c8d))
* **users:** structured output for the users and roles tools ([5c34c3b](https://github.com/LS-Instruments/op-mcp/commit/5c34c3baf2a9caed5ea71814ad29106e6f89beba))
* **versions:** structured output for the versions tools ([0f63083](https://github.com/LS-Instruments/op-mcp/commit/0f63083d0df3f9bf153161d3daeb41a145ab582a))
* **work_packages:** structured output for the reference lists, activities and allowed values ([4248342](https://github.com/LS-Instruments/op-mcp/commit/4248342e97b2b1f3bd05ae0649ae5253408de142))
* **work_packages:** structured output for the work-package reads ([9613fa4](https://github.com/LS-Instruments/op-mcp/commit/9613fa43879a9809ae54eb2cf8acfba09f797c56))
* **work_packages:** structured output for the work-package writes ([3b9d160](https://github.com/LS-Instruments/op-mcp/commit/3b9d160396bc740cf1be369610cae40627360330))
* **work-packages:** accept project-based work package IDs such as PROJ-42 ([#283](https://github.com/LS-Instruments/op-mcp/issues/283)) ([b2224d3](https://github.com/LS-Instruments/op-mcp/commit/b2224d31bfa133c0d043f7425f6321ef484dfaf6))


### Bug Fixes

* only ASCII digits count as an ID in a link ([#358](https://github.com/LS-Instruments/op-mcp/issues/358)) ([d6a2529](https://github.com/LS-Instruments/op-mcp/commit/d6a2529ae0af6684ae9f3e2181cd7de84a41c954))
* **attachments:** a directory as file_path is invalid input ([9da75da](https://github.com/LS-Instruments/op-mcp/commit/9da75da0f37a5069ebabb1bb66d7d9c12bab3946))
* **attachments:** a download redirect that fails names only its scheme and host ([e413398](https://github.com/LS-Instruments/op-mcp/commit/e41339868a51bc3853a31ffff24254d9ae57543e))
* **attachments:** a download redirected to a web page is an error; resolve relative redirects ([#421](https://github.com/LS-Instruments/op-mcp/issues/421)) ([fe1d278](https://github.com/LS-Instruments/op-mcp/commit/fe1d278e84c4b122feabdb0b966eb3ac6c23662c))
* **attachments:** a download refuses a redirect with credentials on OpenProject's address ([4511998](https://github.com/LS-Instruments/op-mcp/commit/451199841e0da9049a56e87fbf6ea0f7e5d3723b)), closes [#421](https://github.com/LS-Instruments/op-mcp/issues/421)
* **attachments:** a redirect to a host that can't be encoded names who sent it ([98ac835](https://github.com/LS-Instruments/op-mcp/commit/98ac8351431b9762d6605da32037917c1402a3b1))
* **attachments:** a save_path outside reads the same, there or not ([1afbc30](https://github.com/LS-Instruments/op-mcp/commit/1afbc30d9132dc0593dd85d75d7c94bb44a5d75e))
* **attachments:** an error from the file storage names only its scheme and host ([89f5369](https://github.com/LS-Instruments/op-mcp/commit/89f5369ecca0fcc9b9b6909a32cceabf7c41a5d2))
* **attachments:** don't call a text file that isn't UTF-8 binary ([0ce7db0](https://github.com/LS-Instruments/op-mcp/commit/0ce7db0b65424b79d1795349733f9fa672451a35)), closes [#277](https://github.com/LS-Instruments/op-mcp/issues/277)
* **attachments:** hide a first answer cut off in its headers too ([9add277](https://github.com/LS-Instruments/op-mcp/commit/9add277d6aaa0fdc46db068223198388309b2e65))
* **attachments:** name only OpenProject's host when aiohttp refuses its answer ([fda9782](https://github.com/LS-Instruments/op-mcp/commit/fda97828e00a6716a9aa2203d96b916cd3858156))
* **attachments:** name the file_path the caller gave, not a link's target ([6a72d6e](https://github.com/LS-Instruments/op-mcp/commit/6a72d6e946cb45a03820e7728618a08bd6262ee0)), closes [#460](https://github.com/LS-Instruments/op-mcp/issues/460)
* **attachments:** one wording in every category ([018a9a1](https://github.com/LS-Instruments/op-mcp/commit/018a9a188cec5df36776273295f470f93abda3ee)), closes [#460](https://github.com/LS-Instruments/op-mcp/issues/460)
* **attachments:** refuse a max_inline_chars below 1 ([4b67692](https://github.com/LS-Instruments/op-mcp/commit/4b676928aaa01d87839f352725faa275c8184a5a)), closes [#448](https://github.com/LS-Instruments/op-mcp/issues/448)
* **attachments:** say "the first character" for a one-character cut ([7c1d4df](https://github.com/LS-Instruments/op-mcp/commit/7c1d4df0acce56fe58b530f0654493e91776c371)), closes [#448](https://github.com/LS-Instruments/op-mcp/issues/448)
* **attachments:** say in the inline download's header whether the text is whole ([a74b0ea](https://github.com/LS-Instruments/op-mcp/commit/a74b0ea89584a8965970fb0ec40810b80957db0f)), closes [#277](https://github.com/LS-Instruments/op-mcp/issues/277)
* **attachments:** the attachments text carries every fact the JSON has ([bba5e3a](https://github.com/LS-Instruments/op-mcp/commit/bba5e3a1918ff2b2ca458acd5089d676f4bde577)), closes [#277](https://github.com/LS-Instruments/op-mcp/issues/277)
* **compat:** an unparseable OpenProject version is unknown, not supported ([#359](https://github.com/LS-Instruments/op-mcp/issues/359)) ([854b449](https://github.com/LS-Instruments/op-mcp/commit/854b4495c4fc69f559ccaea8c36fb1db6436ba5b))
* **conformance:** catch dead expected failures, keep the suite's errors, fit the time limits ([#276](https://github.com/LS-Instruments/op-mcp/issues/276)) ([913d5aa](https://github.com/LS-Instruments/op-mcp/commit/913d5aa4769d31d6bc7113de8556ebcdc2470fae))
* **connection:** test_connection says whether the version is supported ([4fdc60d](https://github.com/LS-Instruments/op-mcp/commit/4fdc60d06abf528c7c8bfbe2d6300108120c559e)), closes [#277](https://github.com/LS-Instruments/op-mcp/issues/277)
* **connection:** the version_untested notice says the version isn't supported ([51ead96](https://github.com/LS-Instruments/op-mcp/commit/51ead966ef545100759b3f7d8490413a9425c520)), closes [#277](https://github.com/LS-Instruments/op-mcp/issues/277)
* **errors:** a path the file system can't encode is "Invalid input" ([#275](https://github.com/LS-Instruments/op-mcp/issues/275)) ([f891cb4](https://github.com/LS-Instruments/op-mcp/commit/f891cb4bb342faeff3ac645550127fe7a8250acc))
* **errors:** a project_id int() refuses is not "Internal error" ([#275](https://github.com/LS-Instruments/op-mcp/issues/275)) ([2a1959f](https://github.com/LS-Instruments/op-mcp/commit/2a1959fbc34e03af1d6734bb3a54dd3e14d25e92))
* **errors:** name the Claude Desktop extension's settings in the 401 hint ([#203](https://github.com/LS-Instruments/op-mcp/issues/203)) ([6f168d1](https://github.com/LS-Instruments/op-mcp/commit/6f168d1bfe6b7f81fe40519cb66bba78aaa1ff79))
* **errors:** say that a rejected API key may have expired; name scope errors ([#285](https://github.com/LS-Instruments/op-mcp/issues/285)) ([e7cc397](https://github.com/LS-Instruments/op-mcp/commit/e7cc3975a5dd8be6725ad80333a212f7cdec00fe))
* **http:** a trailing dot names the same host; pin the loopback-Origin rule ([#280](https://github.com/LS-Instruments/op-mcp/issues/280)) ([17bf83e](https://github.com/LS-Instruments/op-mcp/commit/17bf83ea104e260cec9ecdb13698ea2e67a3daca))
* **http:** name the hosts listed with * on the startup line ([#280](https://github.com/LS-Instruments/op-mcp/issues/280)) ([d02846e](https://github.com/LS-Instruments/op-mcp/commit/d02846e6d708cca99229f2be331c87b82941d1ee))
* **memberships:** read a member's kind from the link's resource segment ([#353](https://github.com/LS-Instruments/op-mcp/issues/353)) ([19624e4](https://github.com/LS-Instruments/op-mcp/commit/19624e49a1d8db37d0161c62aee228e606ac24a2))
* **news:** a list of one says "1 news entry" ([2eccf5d](https://github.com/LS-Instruments/op-mcp/commit/2eccf5d2bcb4ea507af167b885b87e1369109405))
* **news:** a page past the end of the list gives its place and the total ([528b34e](https://github.com/LS-Instruments/op-mcp/commit/528b34e35dc05230f10baa73738820bc0b7512e5))
* **news:** a summary with line breaks keeps list_news's layout ([42061f7](https://github.com/LS-Instruments/op-mcp/commit/42061f799df4aca654aa2c68dca769f510499c4a))
* **news:** get_news's text no longer links API paths ([53c6231](https://github.com/LS-Instruments/op-mcp/commit/53c62317d1c6c9ce2ce2220e0493b98f3e01f374))
* **news:** say that a news write happened when its answer can't be read ([015cf9b](https://github.com/LS-Instruments/op-mcp/commit/015cf9ba691c9b78427b69de327a4703bffe849c))
* **news:** the news text carries every fact the JSON has ([c7f19e2](https://github.com/LS-Instruments/op-mcp/commit/c7f19e2d49d83549fbfbf75367217071bff591f0))
* **output:** a line break in a listed name, title or description keeps the list's layout ([1ca6987](https://github.com/LS-Instruments/op-mcp/commit/1ca6987f05ca7802d7d8c2a00c75565b4893b4f4))
* **output:** lists print status, type, priority, role and activity names on one line ([c44b163](https://github.com/LS-Instruments/op-mcp/commit/c44b163f770c16e5a854682efbb2d26f1fb2d733))
* **output:** the schedule-change report prints each subject on one line ([4a0d40f](https://github.com/LS-Instruments/op-mcp/commit/4a0d40f80ad5f36389759d93b6ff86afb4073f15))
* **projects:** only the API path names a portfolio or program ([#270](https://github.com/LS-Instruments/op-mcp/issues/270)) ([9ff0066](https://github.com/LS-Instruments/op-mcp/commit/9ff006605b31ca7d6e5cbaa1f678e4c51470f4dd))
* **projects:** report a failed parent lookup by its own cause in create_project ([3a5eb80](https://github.com/LS-Instruments/op-mcp/commit/3a5eb80e49150c6c8028ca2c436238c3c3dce3eb)), closes [#409](https://github.com/LS-Instruments/op-mcp/issues/409)
* **projects:** the projects text carries every fact the JSON has ([1360266](https://github.com/LS-Instruments/op-mcp/commit/1360266b738190c87fa4efd4de7566f6f41f2417))
* **projects:** the tree view prints the projects on a parent cycle ([ceb5485](https://github.com/LS-Instruments/op-mcp/commit/ceb5485c0b9759312857a20938c4a7e1465ca21f))
* **relations:** give a relation's lag in working days ([801efc3](https://github.com/LS-Instruments/op-mcp/commit/801efc3691349358a86ca3b3176c6295772c0f00))
* **relations:** the relation tools' text carries every fact the JSON has ([70ac1c2](https://github.com/LS-Instruments/op-mcp/commit/70ac1c2ab4c485501087cdfe84a004ccc68ddf60))
* **settings:** never log a pasted key or a proxy password; one line for an unknown ~user ([#279](https://github.com/LS-Instruments/op-mcp/issues/279)) ([261826f](https://github.com/LS-Instruments/op-mcp/commit/261826f3d97a6255ae7bc8ac8b8f2aa8d2a6f664))
* **settings:** one line naming the variable instead of a traceback; --port 0 honoured ([#279](https://github.com/LS-Instruments/op-mcp/issues/279)) ([01887a0](https://github.com/LS-Instruments/op-mcp/commit/01887a08f40935661d165fde8476f89724f956fa))
* **settings:** refuse an OPENPROJECT_URL whose host has a space in it ([#203](https://github.com/LS-Instruments/op-mcp/issues/203)) ([4a7d0f7](https://github.com/LS-Instruments/op-mcp/commit/4a7d0f7dbc366a93c2c02325b796edfe86c6c6ef))
* **settings:** refuse credentials in OPENPROJECT_URL at start-up ([4ff0335](https://github.com/LS-Instruments/op-mcp/commit/4ff03357368a2df0a659cb82a2d41a717bf03428))
* **skill:** delete the follows relations inside a subtree before deleting it ([#385](https://github.com/LS-Instruments/op-mcp/issues/385)) ([49f36f1](https://github.com/LS-Instruments/op-mcp/commit/49f36f148976eca76b2afb37504f2bf2279379af))
* **skill:** read the scheduling mode of each item a date move can move ([0a3d22c](https://github.com/LS-Instruments/op-mcp/commit/0a3d22c384e14d590d8f3551e9e55354f413005f)), closes [#406](https://github.com/LS-Instruments/op-mcp/issues/406)
* **skill:** the Delete and Change-work recipes read what they propose to change ([18202b6](https://github.com/LS-Instruments/op-mcp/commit/18202b6e5a3aae357a4d9eef7665013be0aa1c04))
* **sprints:** count one sprint in the singular, and word an empty page and backlog as the other lists do ([0703a08](https://github.com/LS-Instruments/op-mcp/commit/0703a08bb7d8dfee291e24dbcafe49a70406d114))
* **sprints:** read a sprint's status from its URN, and count the work packages that came back ([#351](https://github.com/LS-Instruments/op-mcp/issues/351)) ([9665631](https://github.com/LS-Instruments/op-mcp/commit/96656319b60c6ae3f31a160551435751f564b72e))
* **sprints:** say when a sprint has no dates, and how many were scanned when a scan stops early ([#357](https://github.com/LS-Instruments/op-mcp/issues/357)) ([3a165e7](https://github.com/LS-Instruments/op-mcp/commit/3a165e7d74e8ecd1086a77b64d7cbe39415bae10))
* **sprints:** the sprint tools' text carries every fact the JSON has ([b4b2623](https://github.com/LS-Instruments/op-mcp/commit/b4b262349bf74d4106c654e0297c5d7bd3e830f2))
* **time_entries:** a hidden work package reads as versions word a hidden project ([1dffb3c](https://github.com/LS-Instruments/op-mcp/commit/1dffb3c4de52e62e39d327ab873576086d8b32c3))
* **time_entries:** a write's confirmation lists its references in the list's order ([2c91fa5](https://github.com/LS-Instruments/op-mcp/commit/2c91fa590931d5d0121ce226cd95698cc406396a))
* **time_entries:** print each entry's work package, user and activity from its links ([#354](https://github.com/LS-Instruments/op-mcp/issues/354)) ([2ec062a](https://github.com/LS-Instruments/op-mcp/commit/2ec062a87285298c3acaca8b017c232b65cc67ae))
* **time_entries:** read hours and their total exactly from the durations ([ef3ded5](https://github.com/LS-Instruments/op-mcp/commit/ef3ded5f53fe6cd2b80019f6772314e4dc2ea6a5)), closes [#277](https://github.com/LS-Instruments/op-mcp/issues/277)
* **time_entries:** the time entries text carries every fact the JSON has ([edbd23b](https://github.com/LS-Instruments/op-mcp/commit/edbd23b99b61fa99096f8f2ddf23a8fde2750f2d)), closes [#277](https://github.com/LS-Instruments/op-mcp/issues/277)
* **tools:** a create answered with no item may have created it ([#424](https://github.com/LS-Instruments/op-mcp/issues/424)) ([da00d2c](https://github.com/LS-Instruments/op-mcp/commit/da00d2ce8266dc589100ab16a997c7888bf9818b))
* **tools:** an update answered with no item is an Internal error ([c2391a6](https://github.com/LS-Instruments/op-mcp/commit/c2391a6a83e3b78ca1de7224ccfa09ac21a1641b))
* **tools:** create_work_package keeps the created item when setting its status answers empty ([#424](https://github.com/LS-Instruments/op-mcp/issues/424)) ([b799353](https://github.com/LS-Instruments/op-mcp/commit/b7993532ab3659bf1a18900d8db3d344a72b3827))
* **tools:** word each list tool's paging errors like its other argument errors ([e2b491e](https://github.com/LS-Instruments/op-mcp/commit/e2b491e7e076079bb855016785888578948e7caf)), closes [#429](https://github.com/LS-Instruments/op-mcp/issues/429)
* **tools:** word every argument error a tool raises like the ones from below it ([bc496e8](https://github.com/LS-Instruments/op-mcp/commit/bc496e8b261172bc5b28be2840b2a51cc668074d)), closes [#440](https://github.com/LS-Instruments/op-mcp/issues/440)
* **tools:** word list_time_entry_activities' missing-context error like its other argument errors ([9511b18](https://github.com/LS-Instruments/op-mcp/commit/9511b185a834ffc5d4c25a7314427bf831810efb)), closes [#429](https://github.com/LS-Instruments/op-mcp/issues/429)
* **transport:** a success answer that isn't JSON is an error naming OPENPROJECT_URL ([#203](https://github.com/LS-Instruments/op-mcp/issues/203)) ([be412b9](https://github.com/LS-Instruments/op-mcp/commit/be412b9eaa32207f807221f092cdeb4b792eb7e3))
* **transport:** an empty answer to a form read is an error naming OPENPROJECT_URL ([#424](https://github.com/LS-Instruments/op-mcp/issues/424)) ([0f73d1e](https://github.com/LS-Instruments/op-mcp/commit/0f73d1e5cfb342725959f70340c2c8e5fad7465e))
* **transport:** an empty success answer to a read is an error naming OPENPROJECT_URL ([#203](https://github.com/LS-Instruments/op-mcp/issues/203)) ([9b5d269](https://github.com/LS-Instruments/op-mcp/commit/9b5d26937263ea335e21ee0916834f1fb36c64c0))
* **transport:** an error answer that isn't JSON is never quoted whole ([#422](https://github.com/LS-Instruments/op-mcp/issues/422)) ([55a50aa](https://github.com/LS-Instruments/op-mcp/commit/55a50aa2c58b869e519c802c86fe4fa09c315f3e))
* **transport:** an error answer without a body says so ([22568c8](https://github.com/LS-Instruments/op-mcp/commit/22568c8036d214c79d4faf2f9f2f7f135994420e))
* **transport:** JSON that isn't OpenProject's error is cut like other text ([86e0d3d](https://github.com/LS-Instruments/op-mcp/commit/86e0d3df997c05eaca1ae6206896b7f8b51b8e48))
* **transport:** keep a proxy's refusal, without its credentials ([e00921a](https://github.com/LS-Instruments/op-mcp/commit/e00921a5407fd0e7a9afdc3bfbf2d1142a1c5bb8)), closes [#445](https://github.com/LS-Instruments/op-mcp/issues/445)
* **transport:** keep aiohttp's reason for a body it can't decode ([0db54e5](https://github.com/LS-Instruments/op-mcp/commit/0db54e5a9c46df509650503315bf665894ede8d5))
* **transport:** name a followed redirect to a host the IDNA codec refuses ([bc25555](https://github.com/LS-Instruments/op-mcp/commit/bc2555581389f5ca0335178c6160840ccd4c38e8))
* **transport:** name a redirect to OpenProject with credentials ([8ae6937](https://github.com/LS-Instruments/op-mcp/commit/8ae69374e386a61f8da96a2dbf5316e87752999f))
* **transport:** never quote a body aiohttp's pure-Python parser refuses ([13a0ec4](https://github.com/LS-Instruments/op-mcp/commit/13a0ec4dc6f2da6b71aaae88986162914267109a))
* **transport:** never quote a redirect's Location aiohttp won't follow ([f57bffc](https://github.com/LS-Instruments/op-mcp/commit/f57bffccca91b8374a77ad855eccd1906d5ffdc2))
* **transport:** never quote a refused or cut-off answer's headers ([587d419](https://github.com/LS-Instruments/op-mcp/commit/587d4197d7973d92115589ff588b17393331fe80)), closes [#445](https://github.com/LS-Instruments/op-mcp/issues/445)
* **transport:** refuse a malformed trailer under aiohttp's C parser too ([3bc0ecd](https://github.com/LS-Instruments/op-mcp/commit/3bc0ecd76a41eddfe63bd7e179cb88cfea2b81be))
* **transport:** the 404 hint names OPENPROJECT_URL as a possible cause ([#203](https://github.com/LS-Instruments/op-mcp/issues/203)) ([a419df7](https://github.com/LS-Instruments/op-mcp/commit/a419df786806ef07104982e4ad889a68ccde628d))
* **users,memberships:** list headings count in the singular for one ([5977c7e](https://github.com/LS-Instruments/op-mcp/commit/5977c7e9c5c37e98080d0a3e3c692b4f46263535))
* **users,memberships:** the users, roles and memberships text carries every fact the JSON has ([416cf8a](https://github.com/LS-Instruments/op-mcp/commit/416cf8aa347f7f0b2f1ababc7eb98f3dd22d73f5))
* **users:** a user's hidden login, status and timestamps read "not shown to this API key" ([d2ee164](https://github.com/LS-Instruments/op-mcp/commit/d2ee164fb1405423fcd8304854e6774bc7451430))
* **users:** check_permissions reports a failed request with its category ([#203](https://github.com/LS-Instruments/op-mcp/issues/203)) ([15eb49b](https://github.com/LS-Instruments/op-mcp/commit/15eb49b63f57dc16f09aa3ad214b47e5bb43194c))
* **users:** drop get_role's permissions block, which OpenProject never sends ([#352](https://github.com/LS-Instruments/op-mcp/issues/352)) ([da288fc](https://github.com/LS-Instruments/op-mcp/commit/da288fc96254d73e9e9f747fb1729c4c8047b3a9))
* **users:** get_role says when it couldn't find out a role's kind ([ac049e0](https://github.com/LS-Instruments/op-mcp/commit/ac049e0f9457ef3ebb953fab22099e6a1746fc21))
* **versions:** the versions text carries every fact the JSON has ([c2fb9f2](https://github.com/LS-Instruments/op-mcp/commit/c2fb9f227e5fd766cb723a7ca3a6af8384d68147)), closes [#277](https://github.com/LS-Instruments/op-mcp/issues/277)
* **work_packages,hierarchy:** count one work package in the singular ([6b398b5](https://github.com/LS-Instruments/op-mcp/commit/6b398b58b56c46e7b7a69d1fcbb57dcef23aeea2))
* **work_packages,hierarchy:** the work-package reads' text carries every fact the JSON has ([634e451](https://github.com/LS-Instruments/op-mcp/commit/634e451783c4ed1882f23218e1bdefdeafd3ccdd))
* **work_packages:** give every fact of the writes in their text ([ea77b71](https://github.com/LS-Instruments/op-mcp/commit/ea77b717e40e0f353f77496be9b2ddc2379381bc))
* **work_packages:** give the writes' rescheduling report in full ([e7552f4](https://github.com/LS-Instruments/op-mcp/commit/e7552f4a8730922ab922c7d30d1059abe12fd8ed))
* **work_packages:** say when a merged comment's Created time is ([0710177](https://github.com/LS-Instruments/op-mcp/commit/07101777b1c0b5504840613b717cef1e35911a1c))
* **work_packages:** the reference lists' and activities' text carries every fact the JSON has ([038a0e7](https://github.com/LS-Instruments/op-mcp/commit/038a0e74c304a08b02422c64b682eeae303bf287))
* **work_packages:** word the report's nulls, a new work package's project and an inactive priority as they mean ([8497e6d](https://github.com/LS-Instruments/op-mcp/commit/8497e6d41323b4ccf899bfaa4318d75598200b8c))
* **work-packages:** a blank status_ids means every status over MCP too ([#314](https://github.com/LS-Instruments/op-mcp/issues/314)) ([f55d516](https://github.com/LS-Instruments/op-mcp/commit/f55d516394d4254b962b76d829c01803cebfc17f))
* **work-packages:** a page past the end keeps the total in its header ([#233](https://github.com/LS-Instruments/op-mcp/issues/233)) ([a55f04b](https://github.com/LS-Instruments/op-mcp/commit/a55f04b867167585385d2e4712ed95e738a5fc51))
* **work-packages:** activities name the user who made each change ([#355](https://github.com/LS-Instruments/op-mcp/issues/355)) ([3cb7d8e](https://github.com/LS-Instruments/op-mcp/commit/3cb7d8e6fb8cf5c71e93a27fac2c4b751be633d9))
* **work-packages:** allowed values and write results print the real values; track target versions ([#350](https://github.com/LS-Instruments/op-mcp/issues/350)) ([9ae18ba](https://github.com/LS-Instruments/op-mcp/commit/9ae18bad0df32f8cfc4cb9a322c047d8062f2127))
* **work-packages:** allowed values name list custom-field options and parent candidates ([#356](https://github.com/LS-Instruments/op-mcp/issues/356)) ([792a7b3](https://github.com/LS-Instruments/op-mcp/commit/792a7b32a022faf26aa973b611afe8b156b63714))
* **work-packages:** let list_work_packages' argument errors reach the registration ([a9923a9](https://github.com/LS-Instruments/op-mcp/commit/a9923a935dca64ce1af4025ab7c4e730cdbb5483)), closes [#409](https://github.com/LS-Instruments/op-mcp/issues/409)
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

* **settings:** name the OPENPROJECT_URL reading among the 2.0 changes ([#203](https://github.com/LS-Instruments/op-mcp/issues/203)) ([d42a533](https://github.com/LS-Instruments/op-mcp/commit/d42a533b6997df7372c1bcc131b62f6956f45553))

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
