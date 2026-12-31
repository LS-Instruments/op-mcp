"""The answers of an MCP server as Claude Desktop's model reads them (#634).

Claude Code gives its model the structured part (JSON) of a tool's answer
when there is one, Claude Desktop the text (ADR 0006). Without the structured
part, Claude Code falls back to the text. So a test through ``claude -p``
with this relay in front of op-mcp shows how Claude works from the text.

    python tests/agent_evals/text_only.py -- <the server's command>

starts the server and passes every message on, the server's answers without
their structured part. Standard library only: it runs from any Python.
"""

import json
import subprocess
import sys
import threading
from typing import Any


def without_json(message: dict[str, Any]) -> dict[str, Any]:
    """An answer of the server without its structured part, or, for a list of
    tools, without the schemas that promise one: a client may refuse a tool's
    answer that lacks what its schema promises. Anything else is unchanged."""
    result = message.get("result")
    if not isinstance(result, dict):
        return message
    slim = {k: v for k, v in result.items() if k != "structuredContent"}
    if isinstance(result.get("tools"), list):
        slim["tools"] = [
            {k: v for k, v in tool.items() if k != "outputSchema"}
            for tool in result["tools"]
        ]
    return {**message, "result": slim}


def slim_line(line: bytes) -> bytes:
    """One line of the server's output, slimmed if it is a message."""
    try:
        message = json.loads(line)
    except ValueError:
        return line
    if not isinstance(message, dict):
        return line
    return json.dumps(without_json(message)).encode() + b"\n"


def main(argv: list[str]) -> int:
    if argv[:1] != ["--"] or len(argv) < 2:
        print("usage: text_only.py -- <the server's command>", file=sys.stderr)
        return 2
    server = subprocess.Popen(argv[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert server.stdin is not None and server.stdout is not None
    stdin, stdout = server.stdin, server.stdout

    def requests() -> None:
        try:
            for line in sys.stdin.buffer:
                stdin.write(line)
                stdin.flush()
            stdin.close()
        except OSError:  # the server has ended; its exit code says why
            pass

    threading.Thread(target=requests, daemon=True).start()
    for line in stdout:
        sys.stdout.buffer.write(slim_line(line))
        sys.stdout.buffer.flush()
    return server.wait()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
