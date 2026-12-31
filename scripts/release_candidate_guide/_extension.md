## Part 2: Install the candidate extension over {{previous}} (Windows, 25 min)

This part does the extension's own checks: the update from {{previous}},
the settings dialog, the tool names, the Python, and the logs. Run the
commands in **PowerShell**.

**To quit Desktop on Windows,** right-click Claude's icon next to the clock
and choose **Quit**. Closing the window is not enough.

### 2.1 Record the versions

1. In Claude Desktop, open the **About** window (menu **☰** at the top left →
   **Help**). Write down the version, for example `19.xxxx.x (abcdef)`.
2. Find out where Desktop was installed from:

   ```powershell
   Get-AppxPackage *Claude* | Select-Object Name, Version
   ```

   `AnthropicPBC.Claude` is the **Microsoft Store** install; `Claude` is the
   **claude.com download**.
3. Windows **Settings → System → About**: write down the edition and the
   version.
4. Write down the model you will use in the tested conversations (shown next
   to the message box). Use the same one throughout.
5. Compare the Desktop version with `{{desktop_floor}}`, the oldest the
   candidate extension installs on. Compare number by number from the left:
   the first number that differs decides. For example, `{{desktop_later}}` is
   later, `{{desktop_older}}` is older.
6. If it is older, update Desktop (menu **☰** → **Help** → **Check for
   Updates…**, or Microsoft Store → **Library** → **Get updates**).
7. If you updated it, write down the new version too.

- [ ] Pass / Fail: ___ (Desktop ___, from claude.com / Store, Windows ___, model ___; {{desktop_floor}} or later: yes / updated from ___)

### 2.2 Back up your Desktop configuration

1. Keep a copy of Desktop's configuration file:

   ```powershell
   Copy-Item "$env:APPDATA\Claude\claude_desktop_config.json" "$env:USERPROFILE\claude_desktop_config.backup.json"
   ```

2. If it says that the file doesn't exist, look where **Edit Config** shows
   it, and copy it from there. The button is in **Settings**, under
   **Developer** or **Local MCP servers**, depending on Desktop's version.
3. Write down which op-mcp you have installed now, so that you can put it
   back at the end: an extension (Settings → Desktop app → Extensions →
   Manage, and its version), a manual `openproject` entry in the file, or
   none.

- [ ] Pass / Fail: ___ (I had: ___)

### 2.3 Only the candidate: no other op-mcp, no skill, no memory

1. If the configuration file has an `openproject` entry under `mcpServers`,
   delete that entry (keep the rest of the file valid JSON) and save.
2. Remove any other OpenProject connector or extension you have, **except**
   an op-mcp **{{previous}}** extension: keep that one for the update check.
3. Click **Plugins** in Claude's sidebar. If **Your plugins** lists
   "Openproject project management" (**the skill**), write down its version
   and delete it: these checks run without it.
4. Turn Claude's memory off: **Settings** → **Capabilities** → **Memory**,
   every switch there. Write down which were on. With memory on, Claude can
   answer from an earlier conversation instead of the tool.
5. Quit Desktop, and open it again.

- [ ] Pass / Fail: ___ (skill before: ___; memory before: ___)

### 2.4 Install {{previous}} first (skip if you already have the {{previous}} extension)

1. Download the {{previous}} extension:

   ```powershell
   curl.exe -L -o "$env:USERPROFILE\Downloads\op-mcp-{{previous}}.mcpb" https://github.com/LS-Instruments/op-mcp/releases/download/v{{previous}}/op-mcp.mcpb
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

   ```powershell
   curl.exe -L -o "$env:USERPROFILE\Downloads\op-mcp-{{version}}.mcpb" https://github.com/LS-Instruments/op-mcp/releases/download/v{{version}}/op-mcp.mcpb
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

1. Open the extension's settings: **Settings → Desktop app → Extensions →
   Manage → op-mcp → Configure**. Write down the exact menu path you used.
2. Look at the dialog.
3. In the address field, enter a **page address** instead of the plain one:

   ```text
   http://{{address}}:8080/projects/{{identifier}}/work_packages
   ```

4. Keep the token. Click **Save**. Make sure the extension is switched on.
5. Wait for the first start. It can take a few minutes the first time
   (Desktop downloads Python and the packages).
6. Open Settings → **Local MCP servers** → op-mcp → **Advanced options**, and
   look whether `OPENPROJECT_API_KEY` shows the token in plain text. Write
   down "shown" or "hidden". Take no screenshot of this page.

**Expected (step 2):** two fields, **OpenProject address** and **OpenProject
API token**, each with a short description; the token is masked (dots).
**Step 6:** both answers are fine. Desktop showed it so far, and the README
and the site warn about it: "hidden" means that the warning can go (#697).

- [ ] Pass / Fail: ___ (menu path: ___; token in Advanced options: shown / hidden)

### 2.8 The logs: start-up and address

1. In Explorer, open `%LOCALAPPDATA%\Claude\Logs`: the commands of this
   guide look there.
2. If it holds no `mcp-server-op-mcp.log`, click **Open Logs Folder**
   (Desktop → Settings → **Developer**, in versions that have that page), and
   put the folder it opens in the commands.
3. Run:

   ```powershell
   Select-String -Path "$env:LOCALAPPDATA\Claude\Logs\mcp-server-op-mcp.log" -Pattern "is read as", "error" | Select-Object -Last 5 | ForEach-Object Line
   ```

**Expected:** a line `OPENPROJECT_URL is read as http://{{address}}:8080
(cut at /projects)`, and no start-up error after it.

- [ ] Pass / Fail: ___

### 2.9 The logs: which uv Desktop used

1. Run:

   ```powershell
   Select-String -Path "$env:LOCALAPPDATA\Claude\Logs\*.log" -Pattern "UV Discovery" | Select-Object -Last 3 | ForEach-Object Line
   ```

**Expected:** with a uv of your own on this computer, `[UV Discovery] ✓
Found system UV: uv.exe`; without one, a line with `System UV not found`
(it goes on with `downloading bundled version...` or `using bundled
version`). All are fine: write the line down.

- [ ] Pass / Fail: ___ (UV Discovery line: ___)

### 2.10 The Python

1. Run:

   ```powershell
   Get-ChildItem "$env:APPDATA\Claude", "$env:LOCALAPPDATA\Claude" -Recurse -Filter python.exe -ErrorAction SilentlyContinue | Where-Object FullName -like "*op-mcp*\.venv\Scripts\python.exe" | ForEach-Object { $_.FullName; & $_.FullName --version }
   ```

2. Open the folder above `.venv` in Explorer.

**Expected:** step 1 prints one path and `Python {{python}}.x`: write down
the full version. (Desktop may start on a Python {{python}} of your own, and
move to one it downloads after a restart or two: both are fine.) The folder
of step 2 holds a `.venv` folder and a `uv.lock` file.

- [ ] Pass / Fail: ___ (Python {{python}}.___)

### 2.11 The tools

1. Open the extension in Settings → Desktop app → Extensions → Manage →
   op-mcp, and look at its tool list.
2. Open a new chat, click **+** → **Connectors**, and look at the list.

**Expected:** each tool appears once (there are {{tool_count}}), for example
"List news", "Get work package"; op-mcp is listed once under Connectors, and
no other OpenProject server. In a conversation, Desktop's tool-call panel
names the server **op-mcp**.

- [ ] Pass / Fail: ___

### 2.12 The token never appears in the logs

1. Copy `<your-test-key>` to the clipboard (from where you stored it).
2. Run:

   ```powershell
   $t = Get-Clipboard; $found = @(Select-String -Path "$env:LOCALAPPDATA\Claude\Logs\*" -SimpleMatch -Pattern $t -List); $found.Path; "searched for $("$t".Length) characters; files with them: $($found.Count)"; $t = $null
   ```

3. If it says `searched for 0 characters`, the clipboard was empty: repeat
   steps 1 and 2.
4. Copy something else, so that the token leaves the clipboard.

**Expected:** no file names, then the token's length and `files with them:
0`. A file name means the token is in a log: **a failure**, and a leak.

- [ ] Pass / Fail: ___

### 2.13 The Claude Desktop version the extension needs

The extension declares the oldest Claude Desktop it installs on, as the
range `>={{desktop_floor}}`; Desktop refuses it on an older version. Your
Desktop is that version or later (step 2.1).

1. Open Settings → Desktop app → Extensions → Manage → op-mcp, and look at
   its version.

**Expected:** op-mcp **{{bundle_version}}** is installed, and 2.6 showed no
message that this Desktop is too old. A refusal on this Desktop is **a
failure**.

- [ ] Pass / Fail: ___ (Desktop ___, extension installed without a refusal: yes / no)
