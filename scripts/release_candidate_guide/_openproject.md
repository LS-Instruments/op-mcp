## Part 1: The test OpenProject (20 min)

Claude starts a separate OpenProject in Docker on the Mac, reachable from
the Windows computer, with made-up data: two private projects, three news
entries, three users and a work package. You then create your own API
token in it, on Windows.

**Only a Windows computer, no Mac?** Set it up as
[With one Windows computer only](https://github.com/LS-Instruments/op-mcp/blob/main/docs/release-candidate-testing.md#with-one-windows-computer-only)
says, and start the test OpenProject with the command there. Then:

- Skip steps 1.1 to 1.3. Open `http://127.0.0.1:8080` in a browser on Windows
  and go on with step 1.4. In Ubuntu, in the clone,
  `cat {{password_file}}` shows the password.
- Run what a later step sends to Claude Code about the test OpenProject, its
  removal at the end above all, in that same clone in Ubuntu.
- Do Part 4 from the guide on {{plan}}, with your own numbers from step 1.6.
- Skip everything on the Mac, and write "not run: no Mac" in the results.

### 1.1 Choose an address both computers reach

1. On the Mac, open **Terminal** and run:

   ```bash
   ipconfig getifaddr en0 || ipconfig getifaddr en1
   ```

   It prints the Mac's address on your network, for example `10.0.0.5`.
   This is the address to use when Windows is on the same network.
2. If Windows is somewhere else (at work, say) and you reach it over a VPN,
   use the Mac's address **in the VPN** instead: the VPN app shows it.
3. Write the address down as `<address>`. Don't post it anywhere.
4. Check it before you go on. On the Mac, run this with your address, and
   leave it running:

   ```bash
   nc -l <address> 8080
   ```

5. On Windows, open **PowerShell** and run this with your address:

   ```powershell
   Test-NetConnection <address> -Port 8080 | Select-Object TcpTestSucceeded
   ```

6. If it says `False`: when macOS asks whether to accept incoming
   connections, click **Allow**; check that both computers are on the same
   network or VPN; then try steps 4 and 5 again.
7. On the Mac, press **Ctrl+C** if the command of step 4 is still running.

**Expected (step 5):** `True`.

- [ ] Pass / Fail: ___

### 1.2 Ask Claude to set up the test OpenProject

1. If Docker Desktop on the Mac has 6 GB of memory or less (Docker Desktop →
   Settings → Resources), ask Claude whether its own test container is
   running, and to finish with it first.
2. In Claude Code on the Mac, in the op-mcp clone, send (with your address
   from step 1.1 in place of `<address>`):

   ```text
   Set up the client check's OpenProject for {{version}}: run uv run --no-project scripts/release_candidate.py test {{version}} --only client-check --address <address> --post
   ```

   (Without Claude, run the command in that sentence yourself, in a clone
   of op-mcp.)
3. Wait until it ends. It takes about 10 minutes the first time (Docker
   downloads OpenProject).

**Expected:** it ends with `client-check: pass` and posts this guide again
on {{plan}}, with your numbers in place of the placeholders. **From now on,
use that copy:** the older one is marked as replaced.

- [ ] Pass / Fail: ___

### 1.3 Check you can reach it from Windows

1. On Windows, open a browser at `http://{{address}}:8080`.
2. If it doesn't load, check that the Mac's firewall lets Docker in (System
   Settings → Network → Firewall → Options), then reload the page.

**Expected:** the OpenProject sign-in page.

- [ ] Pass / Fail: ___

### 1.4 Sign in to the test OpenProject

1. On that page, sign in as `admin`. The password is in the file
   `{{password_file}}` in Claude's checkout (Claude can show it to you;
   never post it).

- [ ] Pass / Fail: ___

### 1.5 Create your API token

1. Open `http://{{address}}:8080/my/access_tokens`.
2. Check that the page exists and has a button **+ API token**.
3. Click **+ API token**.
4. Name it `client check {{version}}`. If it asks for an expiry date, choose
   one at least a week away. Create it.
5. Copy the token now: OpenProject shows it only once. Keep it in a password
   manager or a note that you won't post. This guide calls it
   `<your-test-key>`. Claude doesn't need it: never paste it in a
   conversation.

- [ ] Pass / Fail: ___ (page exists, button reads "+ API token")

### 1.6 Your values

{{values_note}}

| Value | Yours |
|---|---|
| The test OpenProject | `http://{{address}}:8080`, OpenProject {{openproject_version}} |
| `<your-test-key>` | the token from step 1.5 (never post it) |
| `<project ID>` (*Client check {{version}}*, private) | {{project_id}} |
| `<target project ID>` (*Move target {{version}}*, private) | {{target_project_id}} |
| `<entry ID>` (the news entry "Build server maintenance") | {{entry_id}} |
| `<WP ID>` (the work package "Move preview test") | {{wp_id}} |
| `<meeting ID>` (the meeting "Weekly status") | {{meeting_id}} |
| `<attachment ID>` (the file *bench-log.bin* on "Move preview test") | {{attachment_id}} |
| Dana Example's user ID (a member of *Client check* only) | {{dana_id}} |
| Eli Example's user ID (a member of *Move target* only) | {{eli_id}} |
| Finn Example's user ID (a member of neither) | {{finn_id}} |

The test data, made up: *Client check {{version}}* holds three news entries
(*Office move*, *Holiday schedule*, then *Build server maintenance*, whose
summary ends with the code word `HERON`), one work package, *Move preview
test*, with a file, *bench-log.bin*, and one meeting, *Weekly status*, with three topics on its agenda. The test OpenProject also has OpenProject's own demo projects: as its
admin you see them too.

- [ ] Pass / Fail: ___
