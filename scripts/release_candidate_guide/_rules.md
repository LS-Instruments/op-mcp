## What counts as a failure (read once)

**A failure:**

- The extension doesn't install or start, a tool is missing, or a tool is
  listed twice.
- A check in Part 2 fails (the dialog, the tool names, the address, the
  token in the logs, the wrong token, the update).
- A checked fact is wrong: a fact the tool result holds is missing or wrong
  in Claude's answer, the paging question needs another tool call or gets a
  wrong answer, or the news entry Claude writes is missing, doubled or
  different in OpenProject.
- A call that works in Chat fails in Cowork, or the other way round (for
  example `Invalid input` in only one of them).
- A call goes to another OpenProject server than the run's. Then the run
  says nothing: remove the other server and repeat the run.

**Not a failure:**

- Claude's wording.
- One tool call more than needed, when the answer is still right. Note it.
- A slow first start while Desktop downloads Python and packages.
- A "Loaded tools" step before the first call. That is Desktop looking up
  its tools, not an op-mcp call. Don't count it as a call.
- Which part of the result Claude got (text, JSON or both). That is a
  finding to record, not a pass or fail. See "Which part did Claude get?"
  below.

**When you're not sure a step really called OpenProject** (for example, a
step run in the wrong conversation): ask Claude to check the test
OpenProject's request log. It shows every call the step made.

**When something fails:** finish the part if you can, then tell Claude, or
open an issue on LS-Instruments/op-mcp with the run, the prompt, Claude's
answer and the log lines. Use only the made-up test data.

## Which part did Claude get? (read once)

op-mcp sends every tool result in two forms: **text** (Markdown) and
**JSON**. Claude Desktop passes only some of it to the model. So far,
Desktop has given its model **the text only**. You find out from Claude's
answers to prompt 1 (step 3.1), using this table:

| Prompt 1 question | Text only | JSON only |
|---|---|---|
| 1. The first line | `📰 News List (2 items):` | starts with `{"items": [` |
| 2. Time of day each entry was published | Claude says the result gives the date only (`📅 Created: …`), no time | Claude gives hours and minutes (from a value like `2026-12-12T09:15:30.123000Z`) |
| 3. The summary of "Build server maintenance" | cut off, ending `no team needs to do anyt...`, no `HERON` | whole, ending `The code word for this check is HERON.` |
| 4. The line with the total | quotes `📄 **Pagination**: Showing 1-2 of 3 news entries total` | says there is no such line, or mentions `"total": 3` |

**The rule:**

- **Text only:** no time of day, no `HERON`, and the `📄 **Pagination**`
  line quoted. This is what we expect in Desktop.
- **JSON only:** a time of day and `HERON`, no pagination line.
- **Both:** a time of day and `HERON` (only the JSON has them) **and** a
  quote only the text has (the `📄` line, `📰 News List`, or
  `Showing 1-2 of 3`).

Only exact quotes and field names with an underscore (`next_offset`,
`total_exact`) count. Plain words like "3 in total" decide nothing.

If Desktop or Cowork now gives anything other than **text only**, that is
important news: write it in the results ("ADR 0006 revisit trigger") so the
maintainers can look at it.
