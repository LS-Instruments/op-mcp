### How to run the prompts

- **Each prompt starts a new conversation**, unless the step says *same
  conversation*.
- **When Desktop asks to allow a tool call,** allow the ones that only read
  (List news, Get news, Get meeting, and so on), and the write the step names. Deny any
  other write, and note it.
- Check in the tool-call panel that each call goes to **op-mcp** (in runs G
  and H: **openproject**). A call to another server voids the run.
- **Count the calls in that panel** too. Desktop's log for op-mcp may not
  list them. When Claude guides you, it counts them in OpenProject's request
  log.
- What a step changed is checked **in OpenProject**, never from the tested
  Claude's own report. **When Claude guides you,** the Claude that guides
  checks it through OpenProject's API: skip the steps that open
  OpenProject's web page only to check, unless it asks you to look.

### 3.1 Run C, prompt 1: a list

1. Start a new chat.
2. Paste exactly:

   ```text
   Use list_news to list the news of project {{project_id}}, 2 entries per page, with each entry's ID, project and author.
   Then answer from that tool result alone, without calling another tool:
   1. Copy the first line of the tool result exactly as you received it, in a code block.
   2. At what time of day (hours and minutes, UTC) was each entry published?
   3. Quote the summary of "Build server maintenance" word for word, as far as the result gives it.
   4. Copy, exactly as you received it, in a code block, the line of the tool result that says how many entries there are in all. If there is no such line, say so. If the result reached you in more than one part, copy the first line of each part.
   ```

**Expected:**

- One `list_news` call to op-mcp, with the project ID and page size 2.
- Two entries: *Build server maintenance* and *Holiday schedule*, each with
  its ID, project and author.
- Answers 1–4: decide **text only / JSON only / both** with the table in
  "Which part did Claude get?". Expected in Desktop: **text only** (first
  line `📰 News List (2 items):`, no time of day, summary ending `anyt...`
  without `HERON`, the `📄 **Pagination**` line quoted).

- [ ] Pass / Fail: ___ (part: ___; shown by answers ___)
