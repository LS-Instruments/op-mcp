## Part 2: Install the candidate extension over {{previous}} (Mac, 25 min)

This part does the extension's own checks: the update from {{previous}},
the settings dialog, the tool names, the Python, and the logs.

### 2.1 Record the versions

1. In Claude Desktop: menu **Claude → About Claude**. Write down the version,
   for example `19.xxxx.x (abcdef)`.
2. Apple menu → **About This Mac**: write down the macOS version.
3. Write down the model you will use in the tested conversations (shown next
   to the message box). Use the same one throughout.
4. Compare the Desktop version with `{{desktop_floor}}`, the oldest the
   candidate extension installs on. Compare number by number from the left:
   the first number that differs decides. For example, `{{desktop_later}}` is
   later, `{{desktop_older}}` is older.
5. If it is older, update Desktop (menu **Claude → Check for Updates…**).
6. If you updated it, write down the new version too.

- [ ] Pass / Fail: ___ (Desktop ___, macOS ___, model ___; {{desktop_floor}} or later: yes / updated from ___)

### 2.2 Back up your Desktop configuration

1. Claude Desktop → **Settings** → **Developer** → **Edit Config**. This shows
   the file `claude_desktop_config.json`.
2. In Terminal, keep a copy:

   ```bash
   cp ~/Library/Application\ Support/Claude/claude_desktop_config.json ~/Desktop/claude_desktop_config.backup.json
   ```

3. Write down which op-mcp you have installed now, so that you can put it
   back at the end: an extension (Settings → Desktop app → Extensions →
   Manage, and its version), a manual `openproject` entry in the file, or
   none.

- [ ] Pass / Fail: ___ (I had: ___)

### 2.3 Make the candidate the only op-mcp

1. If the config file has an `openproject` entry under `mcpServers`, delete
   that entry (keep the rest of the file valid JSON) and save.
2. Remove any other OpenProject connector or extension you have, **except**
   an op-mcp **{{previous}}** extension: keep that one for the update check.
3. Quit Desktop completely with **Cmd+Q**, then open it again. Closing the
   window is not enough.

- [ ] Pass / Fail: ___

### 2.4 Install {{previous}} first (skip if you already have the {{previous}} extension)

1. Download the {{previous}} extension:

   ```bash
   curl -L -o ~/Downloads/op-mcp-{{previous}}.mcpb https://github.com/LS-Instruments/op-mcp/releases/download/v{{previous}}/op-mcp.mcpb
   ```

2. Desktop → **Settings** → **Desktop app** → scroll to **Extensions** →
   **Manage**. Drag `op-mcp-{{previous}}.mcpb` from Downloads into that
   window. Click **Install**.
3. In **Configure**: OpenProject address `http://{{address}}:8080`,
   OpenProject API token `<your-test-key>`. Click **Save**.
4. Switch the extension on.

- [ ] Pass / Fail: ___

### 2.5 Check {{previous}} works

1. Make sure the {{previous}} extension points at the test OpenProject: its
   **Configure** shows `http://{{address}}:8080`. If it shows another
   address, change it to `http://{{address}}:8080` and the token to
   `<your-test-key>`, and save.
2. Start a new chat and send:

   ```text
   Test the OpenProject connection
   ```

**Expected:** Claude calls `test_connection` on **op-mcp** and reports that
the connection works, OpenProject {{openproject_version}}, supported.

- [ ] Pass / Fail: ___

### 2.6 The update: install the candidate over {{previous}}

1. Download the candidate:

   ```bash
   curl -L -o ~/Downloads/op-mcp-{{version}}.mcpb https://github.com/LS-Instruments/op-mcp/releases/download/v{{version}}/op-mcp.mcpb
   ```

2. Drag `op-mcp-{{version}}.mcpb` into the same Extensions window (Settings
   → Desktop app → Extensions → Manage). Click **Install** (or **Update**).
   Desktop says the extension is unsigned: that is expected.
3. If Desktop asks for the settings again, enter `http://{{address}}:8080`
   and `<your-test-key>`, and click **Save**. Write down whether it asked.

**Expected:**

- the settings are either kept, or asked for again (both are fine);
- the extension now shows version **{{bundle_version}}**;
- there is still one op-mcp extension, not two;
- Desktop showed no message that it is too old for the extension, or
  incompatible with it.

(Claude has checked already that the file was built by the project's release
workflow.)

- [ ] Pass / Fail: ___ (settings kept / asked again: ___)

### 2.7 The settings dialog

1. Open the extension's settings: **Settings → Extensions → op-mcp →
   Configure**. Write down the exact menu path you used.
2. Look at the dialog.
3. In the address field, enter a **page address** instead of the plain one:

   ```text
   http://{{address}}:8080/projects/{{identifier}}/work_packages
   ```

4. Keep the token. Click **Save**. Make sure the extension is switched on.
5. Wait for the first start. It can take a few minutes the first time
   (Desktop downloads Python and the packages).

**Expected (step 2):** two fields, **OpenProject address** and **OpenProject
API token**, each with a short description; the token is masked (dots).

- [ ] Pass / Fail: ___ (menu path: ___)

### 2.8 The logs: start-up and address

1. In Terminal, run:

   ```bash
   grep -h "is read as\|Error\|error" ~/Library/Logs/Claude/mcp-server-op-mcp.log | tail -5
   ```

**Expected:** a line `OPENPROJECT_URL is read as http://{{address}}:8080
(cut at /projects)`, and no start-up error after it.

- [ ] Pass / Fail: ___

### 2.9 The logs: which uv Desktop used

1. In Terminal, run:

   ```bash
   grep -rh "UV Discovery" ~/Library/Logs/Claude/ | tail -3
   ```

**Expected** (you have a uv of your own): `[UV Discovery] ✓ Found system UV:
<path>`. Write the line down.

- [ ] Pass / Fail: ___ (UV Discovery line: ___)

### 2.10 The Python

1. In Terminal, run:

   ```bash
   cat ~/Library/Application\ Support/Claude/Claude\ Extensions/local.mcpb.ls-instruments-ag.op-mcp/.venv/pyvenv.cfg
   ```

2. Then run:

   ```bash
   ls -a ~/Library/Application\ Support/Claude/Claude\ Extensions/local.mcpb.ls-instruments-ag.op-mcp/
   ```

**Expected:** the first shows a line `version_info = {{python}}.x`: write
down the full version. The second lists a `.venv` folder and a `uv.lock`
file. (If the folder isn't there, look in `~/Library/Application
Support/Claude/Claude Extensions/` for the one ending in `op-mcp`, and use
that name.)

- [ ] Pass / Fail: ___ (Python {{python}}.___)

### 2.11 The tools

1. Open the extension in Settings → Extensions → op-mcp, and look at its
   tool list.
2. Open a new chat, click **+** → **Connectors**, and look at the list.

**Expected:** each tool appears once (there are {{tool_count}}), for example
"List news", "Get work package"; op-mcp is listed once under Connectors, and
no other OpenProject server. In a conversation, Desktop's tool-call panel
names the server **op-mcp**.

- [ ] Pass / Fail: ___

### 2.12 The token never appears in the logs

1. Copy `<your-test-key>` to the clipboard (from where you stored it).
2. In Terminal, run:

   ```bash
   grep -rlF "$(pbpaste)" ~/Library/Logs/Claude/ ; echo "exit code $?"
   ```

3. Copy something else, so that the token leaves the clipboard.

**Expected:** no file names, then `exit code 1`. A file name means the token
is in a log: **a failure**, and a leak.

- [ ] Pass / Fail: ___

### 2.13 The Claude Desktop version the extension needs

The extension declares the oldest Claude Desktop it installs on, as the
range `>={{desktop_floor}}`; Desktop refuses it on an older version. Your
Desktop is that version or later (step 2.1).

1. Open Settings → Extensions → op-mcp, and look at its version.

**Expected:** op-mcp **{{bundle_version}}** is installed, and 2.6 showed no
message that this Desktop is too old. A refusal on this Desktop is **a
failure**.

- [ ] Pass / Fail: ___ (Desktop ___, extension installed without a refusal: yes / no)
