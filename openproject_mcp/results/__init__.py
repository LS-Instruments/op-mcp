"""The results the tools return: op-mcp's output contract (ADR 0002).

Models only, with no logic, and nothing imported from the rest of op-mcp
(``tests/test_layers.py``), so a diff here is a change to the output schemas
clients see, unless it touches only hidden fields (ADR 0004). Each tool
returns one result model; the registration helper (``registry.Area.tool``)
renders it as the Markdown text
(``openproject_mcp.presentation``) and sends its JSON dump as
``structuredContent``, described by the output schema fastmcp infers from the
tool's return annotation. The mappers (``openproject_mcp.mapping``) build
the models from OpenProject's HAL responses.

The conventions every model follows are the table in ADR 0002, part 5; the
models shared by every tool are in ``base``.
"""

from openproject_mcp.results.base import Notice, Page, Ref, ResultModel, SentLink

__all__ = ["Notice", "Page", "Ref", "ResultModel", "SentLink"]
