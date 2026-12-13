### 1.4 Sign in to the test OpenProject

1. On the Mac, open `http://{{address}}:8080` in a browser.
2. Sign in as `admin`. The password is in the file `{{password_file}}` in
   Claude's checkout (Claude can show it to you; never post it).

- [ ] Pass / Fail: ___

### 1.5 Create your API token

1. Open `http://{{address}}:8080/my/access_tokens`.
2. Check that the page exists and has a button **+ API token**.
3. Click **+ API token**.
4. Name it `client check {{version}}`. If it asks for an expiry date, choose
   one at least a week away. Create it.
5. Copy the token now: OpenProject shows it only once. Keep it in a password
   manager or a note that you won't post. This guide calls it
   `<your-test-key>`.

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
| Dana Example's user ID (a member of *Client check* only) | {{dana_id}} |
| Eli Example's user ID (a member of *Move target* only) | {{eli_id}} |
| Finn Example's user ID (a member of neither) | {{finn_id}} |

The test data, made up: *Client check {{version}}* holds three news entries
(*Office move*, *Holiday schedule*, then *Build server maintenance*, whose
summary ends with the code word `HERON`) and one work package, *Move preview
test*.

- [ ] Pass / Fail: ___
