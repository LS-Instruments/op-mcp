Release candidate $version of op-mcp, to test before $final. It is a
prerelease: `uvx --python $python op-mcp` without a version, the `latest`
image and the plugin don't get it.

## What changed since $last

$changes

## What to test

- **Claude Code:** start it as `MCP_PROTOCOL_NEGOTIATION=auto claude`;
  without it, Claude Code can skip asking a stdio server about a newer
  protocol revision for up to seven days. The server:
  `uvx --python $python op-mcp==$version`.
- **Claude Desktop and Cowork:** the extension,
  `https://github.com/LS-Instruments/op-mcp/releases/download/$tag/op-mcp.mcpb`.
- **Claude Desktop, configured by hand:**
  `"args": ["--python", "$python", "op-mcp==$version"]`.
- **claude.ai:** the image `ghcr.io/ls-instruments/op-mcp:$version` and the
  skill zip,
  `https://github.com/LS-Instruments/op-mcp/releases/download/$tag/openproject-project-management.zip`.
