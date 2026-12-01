# Generate Test Coverage Report

Analyze test coverage for: $ARGUMENTS (default: all of `openproject_mcp/`)

Steps:

1. Run the unit tests with coverage (network-free; integration tests are deselected;
   needs `uv sync --extra dev` once):
   `uv run pytest -q -m "not integration" --cov=openproject_mcp --cov-report=term-missing:skip-covered`
   For one module, run its tests, measure only that module and skip the floor (it applies
   to the full run), e.g.
   `uv run pytest -q tests/test_cov_versions.py --cov=openproject_mcp.tools.versions --cov=openproject_mcp.api.versions --cov-report=term-missing --cov-fail-under=0`
2. Identify untested code paths
3. Report coverage statistics by module
4. Suggest priority tests to write

A run with `--cov=openproject_mcp` fails below the floor in `pyproject.toml`
(`[tool.coverage.report] fail_under`); CI enforces it with `uv run pytest --cov=openproject_mcp`.
Raise the floor when coverage goes up, never lower it.

For the most critical untested paths, write tests in the existing style:

- Tools (`openproject_mcp/tools/`): fake client via `monkeypatch.setattr(<module>, "get_client", lambda: fake)`,
  call `await <module>.<tool>.fn(...)`; check the `format_error` text when the fake raises
  (`NotFound`, `ValidationError`, `TransportError`, ... from `openproject_mcp.client`)
- Parameter limits: `from tool_args import validate_args` (`tests/tool_args.py`), as in
  `tests/test_news_tools.py`
- Gateways (`openproject_mcp/api/`): HTTP status and error scenarios with `aioresponses`, as in
  `tests/test_client_http.py`
- Services (`openproject_mcp/services/`): the filter JSON, as in `tests/test_services.py`
- Response formatting (`openproject_mcp/utils/formatting.py`) with fixtures from `tests/fixtures/hal.py`

Output format:

- Coverage percentage by file
- List of untested lines
- Priority test recommendations
- Sample test code for critical gaps
