# Claude Code Configuration for OpenProject MCP Server

This directory contains Claude Code configuration files to optimize development workflow.

**Note:** Claude Code reads only `agents/` and `commands/` here. `config.json` and `hooks.json` are not Claude Code formats and have no effect; they document the project's commands and suggested hooks. Real settings and hooks go in `.claude/settings.json` (shared) or `.claude/settings.local.json` (personal).

## 📁 Structure

```
.claude/
├── agents/           # Custom subagents
│   ├── mcp-reviewer.md      # Code review specialist
│   ├── api-explorer.md      # Fast codebase navigation
│   ├── api-documenter.md    # API documentation writer
│   └── test-generator.md    # Pytest test generation
├── commands/         # Slash commands
│   ├── review-tool.md       # /review-tool - Review tool implementation
│   ├── add-tool.md          # /add-tool - Add new MCP tool
│   ├── test-coverage.md     # /test-coverage - Coverage analysis
│   ├── api-docs.md          # /api-docs - API documentation lookup
│   └── optimize-code.md     # /optimize-code - Performance optimization
├── config.json      # Project commands (reference only, not read by Claude Code)
├── hooks.json       # Suggested hooks (reference only, not read by Claude Code)
├── TESTING_EXAMPLES.md  # Example prompts for manual testing in an MCP client
└── README.md        # This file
```

## 🤖 Custom Subagents

### mcp-reviewer (Sonnet)
Expert code reviewer for MCP tool implementations.

**Usage:**
```
@mcp-reviewer Please review the create_work_package tool implementation
```

**Best for:**
- Pre-merge code reviews
- Checking tool definitions match implementations
- Validating error handling patterns
- Security reviews

### api-explorer (Haiku - Fast!)
Quickly navigate codebase to find patterns and implementations.

**Usage:**
```
@api-explorer Find all tools that handle pagination
@api-explorer Where is authentication implemented?
```

**Best for:**
- Quick searches (runs on Haiku)
- Finding code patterns
- Locating specific implementations
- Understanding codebase structure

### test-generator (Sonnet)
Generate comprehensive pytest tests with proper mocking.

**Usage:**
```
@test-generator Create tests for the list_work_packages tool
```

**Best for:**
- Writing new test files
- Increasing coverage
- Testing error scenarios
- Async/await test patterns

## ⚡ Slash Commands

### /review-tool <tool_name>
Review specific MCP tool implementation.

**Example:**
```
/review-tool create_work_package
```

### /add-tool <endpoint_name>
Scaffold new MCP tool with proper patterns.

**Example:**
```
/add-tool custom_fields
```

### /test-coverage [module]
Analyze test coverage and suggest improvements.

**Example:**
```
/test-coverage
/test-coverage openproject_mcp/tools/sprints.py
```

### /api-docs <endpoint>
Look up OpenProject API documentation.

**Example:**
```
/api-docs work_packages
/api-docs time_entries
```

### /optimize-code <file_or_function>
Analyze and optimize performance bottlenecks.

**Example:**
```
/optimize-code openproject_mcp/tools/work_packages.py
/optimize-code list_work_packages
```

## 🪝 Suggested Hooks (`hooks.json`)

These hooks do not run on their own: Claude Code does not read `hooks.json`. To use one, port its command to the `hooks` section of `.claude/settings.json` (`PreToolUse` / `PostToolUse` with an `Edit|Write` matcher; the hook receives the tool input as JSON on stdin, not in `$TOOL_ARGUMENTS`). A `PreToolUse` hook blocks the call only when it exits with code 2; its stderr is shown to Claude. Any other non-zero exit is a non-blocking error and the edit goes through. The `block` keys in `hooks.json` only describe the intent; Claude Code has no such field.

### Pre-Tool-Use Hooks

1. **protect-env-file**
   - **BLOCKS** attempts to edit the `.env` file (exits 2, message on stderr)
   - Prevents accidental credential exposure

### Post-Tool-Use Hooks

1. **lint-python-after-edit**
   - Runs `uv run ruff check` on the edited Python file (the CI rule set)
   - Non-blocking (reports issues, doesn't undo the edit)

2. **validate-python-syntax**
   - Runs `uv run python -m py_compile` on a written Python file
   - Non-blocking warning on a syntax error

3. **run-tests-after-tool-changes**
   - Runs `uv run pytest -q -m "not integration"` after changes under `openproject_mcp/` or `tests/`
   - Non-blocking (shows a warning if tests fail)

4. **update-requirements**
   - Syncs dependencies after `pyproject.toml` changes
   - Runs `uv sync --extra dev` (plain `uv sync` would remove pytest, ruff and mypy)

## 🎯 Model Selection Strategy

### Default: Sonnet
Use for most development tasks:
- Bug fixes and features
- Code reviews
- Writing tests
- Documentation

### Use Haiku when:
- Quick searches (api-explorer agent)
- Rapid iteration (10+ calls/session)
- Simple refactoring
- Cost optimization needed
- **Benefit**: cheaper and faster than Sonnet

### Use Opus when:
- Complex architectural decisions
- Large-scale refactoring
- Final review before merge
- Deep reasoning required
- **When**: Before production deploys

### Switch Models
```bash
# During session
/model haiku    # Switch to fast mode
/model opus     # Switch to deep thinking
/model sonnet   # Back to default

# At startup
claude --model haiku
```

## 🚀 Quick Start

### 1. Verify Setup
After checkout, Claude Code discovers the agents and slash commands in `.claude/agents/` and `.claude/commands/`.

### 2. Test Slash Commands
```
/api-docs work_packages
```

### 3. Try a Subagent
```
@api-explorer Find all error handling patterns
```

### 4. Run the Checks
The same checks as CI, after a one-time `uv sync --extra dev` (installs pytest, ruff, mypy and pre-commit). [CONTRIBUTING.md](../CONTRIBUTING.md#checks-to-run-locally) explains each one.
```bash
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest --cov=openproject_mcp    # the coverage floor (fail_under) is enforced only with --cov=openproject_mcp
```

## 💡 Best Practices

### When to Use Subagents
1. **Complex tasks** - Use general-purpose or specialized agents early
2. **Exploration** - Use api-explorer (Haiku) for fast searches
3. **Reviews** - Use mcp-reviewer before merging
4. **Testing** - Use test-generator to increase coverage

### Parallel Agent Execution
```
@api-explorer Find authentication flow
@test-generator Create tests for auth methods
```
Spawns 2 agents simultaneously for faster completion.

### Hook Customization
Add hooks to `.claude/settings.json` (not `hooks.json`) to:
- Add custom validation
- Run `uv run ruff format` / `uv run ruff check` after edits
- Run the unit tests

### Command Arguments
Most commands support `$ARGUMENTS`:
```
/review-tool create_work_package
            ^^^^^^^^^^^^^^^^^^^
            This becomes $ARGUMENTS
```

## 🔧 Troubleshooting

### Hooks Not Running
1. Hooks in `.claude/hooks.json` never run; move them to `.claude/settings.json`
2. Check `.claude/settings.json` syntax (valid JSON) and run `/hooks` to see what is loaded
3. Ensure commands are shell-compatible and read their input from stdin

### Subagents Not Found
1. Verify `.claude/agents/*.md` files exist
2. Check YAML frontmatter syntax
3. Restart Claude Code if needed

### Slash Commands Not Appearing
1. Ensure files are in `.claude/commands/`
2. Check Markdown formatting
3. Look for `$ARGUMENTS` placeholder if needed

## 📚 Resources

- [Claude Code Docs](https://code.claude.com/docs)
- [Subagents Guide](https://code.claude.com/docs/en/sub-agents)
- [Hooks Documentation](https://code.claude.com/docs/en/hooks-guide)
- [Best Practices](https://www.anthropic.com/engineering/claude-code-best-practices)

## 🤝 Contributing

When adding new agents/commands:
1. Follow existing naming conventions
2. Add clear descriptions in YAML frontmatter
3. Include usage examples in comments
4. Test before committing
5. Update this README

---

**Pro Tip**: Start with Sonnet for everything. If you find yourself running the same type of query 10+ times, switch to Haiku for that subtask. Save Opus for final reviews and complex decisions.
