"""Tools that return result models, through the registration helper (ADR 0002,
D8 = M2), over MCP in both protocol eras. Network-free.

The helper's wrapper renders the model and returns the Markdown as the one
text block and the model's JSON dump as ``structuredContent``; fastmcp infers
the output schema from the function's return annotation (through
``functools.wraps``' ``__wrapped__``), the one schema source. The tools are
the test area in tests/result_area.py, not op-mcp's.
"""

import inspect
import logging

import pytest
import result_area as ra
from fastmcp import Client, FastMCP
from fastmcp.tools import ToolResult
from jsonschema import Draft202012Validator
from mcp.types import TextContent
from output_contract import ERAS, listing, schema_violations
from pydantic import Field

from openproject_mcp.params import READ_ONLY
from openproject_mcp.registry import Area
from openproject_mcp.results import Page, Ref, ResultModel


@pytest.fixture(params=sorted(ERAS))
async def session(request):
    async with Client(ra.app(), mode=request.param) as client:
        assert client.protocol_version == ERAS[request.param]
        yield client


async def _tools(client) -> dict:
    return {tool.name: tool for tool in await client.list_tools()}


@pytest.mark.parametrize("name", ["list_samples", "get_sample"])
async def test_a_result_model_publishes_its_schema(session, name):
    tool = (await _tools(session))[name]
    schema = tool.output_schema
    assert schema_violations(schema) == []
    Draft202012Validator.check_schema(schema)
    # The model's own fields, in snake_case, every one required, in order.
    expected = {"list_samples": ra.SampleList, "get_sample": ra.Sample}[name]
    assert set(schema["properties"]) == set(expected.model_fields)
    assert schema["required"] == list(expected.model_fields)


async def test_a_str_tool_publishes_no_schema(session):
    assert (await _tools(session))["get_sample_text"].output_schema is None


async def test_the_listing_is_the_same_in_both_eras():
    listings = {}
    for mode in ERAS:
        async with Client(ra.app(), mode=mode) as client:
            listings[mode] = listing(await client.list_tools())
    assert listings["auto"] == listings["legacy"]


async def test_parameters_and_description_are_the_functions(session):
    """The wrapper changes the output only: the parameters and the whole
    docstring, Example section included, are what a str tool publishes."""
    tools = await _tools(session)
    model, text = tools["get_sample"], tools["get_sample_text"]
    assert model.input_schema == text.input_schema
    assert list(model.input_schema["properties"]) == ["sample_id"]
    assert model.description == text.description == inspect.getdoc(ra.get_sample)
    assert "Example:" in model.description
    assert tools["list_samples"].input_schema["properties"]["offset"] == {
        "default": 0,
        "description": "0-based index of the first",
        "minimum": 0,
        "type": "integer",
    }


async def test_the_result_is_the_markdown_and_the_dump(session):
    result = await session.call_tool("list_samples", {"offset": 0})
    assert not result.is_error
    # One text block: the Markdown rendered from the model (ADR 0002, D1 (a)).
    assert len(result.content) == 1
    assert isinstance(result.content[0], TextContent)
    assert result.content[0].text == ra.render(ra.SAMPLE_LIST)
    assert result.content[0].text.startswith("✅ Found 2 sample(s):\n\n**Sample #7**")
    assert "Use `offset=2` to see the next page" in result.content[0].text
    assert result.structured_content == ra.SAMPLE_LIST.model_dump(mode="json")
    # The SDK client validated it against the listed schema (else it raises);
    # validate it here too, as the sample tests do.
    schema = (await _tools(session))["list_samples"].output_schema
    Draft202012Validator(schema).validate(result.structured_content)


async def test_the_sdk_client_rejects_a_result_its_schema_does_not_allow():
    """What the contract test guards against: a payload that doesn't match
    the listed schema fails for SDK clients, in both eras."""
    server = FastMCP("bad")

    @server.tool(output_schema=ra.Sample.model_json_schema(mode="serialization"))
    async def bad() -> ToolResult:
        """Sends a sample without its fields."""
        return ToolResult(content="text", structured_content={"id": 1})

    for mode in ERAS:
        async with Client(server, mode=mode) as client:
            with pytest.raises(RuntimeError, match="Invalid structured content"):
                await client.call_tool("bad", {})


async def test_a_direct_call_returns_the_tool_result():
    result = await ra.get_sample(sample_id=7)
    assert isinstance(result, ToolResult)
    assert result.structured_content == ra.SAMPLE.model_dump(mode="json")
    assert result.content == [TextContent(type="text", text=ra.render(ra.SAMPLE))]


@pytest.mark.parametrize(
    ("name", "arguments", "message"),
    [
        ("render_failure", {}, "Internal error: Failed to render failure: "),
        (
            "wrong_result",
            {},
            "Internal error: Failed to wrong result: wrong_result returned "
            "SampleList, not Sample",
        ),
        # A model that can't hold what the tool got (OpenProject's response,
        # ADR 0003) is op-mcp's fault, not the caller's (#275).
        (
            "get_sample",
            {"sample_id": 8},
            "Internal error: Failed to get sample #8: 1 validation error for Sample",
        ),
    ],
)
@pytest.mark.parametrize("mask_error_details", [False, True])
async def test_rendering_is_inside_the_error_mapping(
    name, arguments, message, mask_error_details
):
    """Building and rendering the result run in the wrapper, so a failure
    there comes back as an error result with its category."""
    for mode in ERAS:
        app = ra.app(mask_error_details=mask_error_details)
        async with Client(app, mode=mode) as client:
            result = await client.call_tool(name, arguments, raise_on_error=False)
        assert result.is_error
        assert result.structured_content is None
        assert result.content[0].text.startswith(message), result.content


@pytest.fixture
def fastmcp_errors():
    """The records fastmcp logs at ERROR or above."""
    records: list[logging.LogRecord] = []
    handler = logging.Handler(logging.ERROR)
    handler.emit = records.append
    logger = logging.getLogger("fastmcp")
    logger.addHandler(handler)
    yield records
    logger.removeHandler(handler)


@pytest.mark.parametrize("mask_error_details", [False, True])
async def test_a_model_that_fails_to_build_is_an_internal_error(
    fastmcp_errors, mask_error_details
):
    """A pydantic ValidationError while building the result is op-mcp's own
    (the arguments were validated before the body ran): "Internal error",
    logged as a fault (ADR 0002, #275)."""
    for mode in ERAS:
        app = ra.app(mask_error_details=mask_error_details)
        async with Client(app, mode=mode) as client:
            result = await client.call_tool(
                "get_sample", {"sample_id": 8}, raise_on_error=False
            )
        assert result.is_error
        text = result.content[0].text
        assert text.startswith("Internal error: Failed to get sample #8: "), text
        assert "id\n  Input should be a valid integer" in text
    assert [r.getMessage() for r in fastmcp_errors] == [
        "Error calling tool 'get_sample'"
    ] * len(ERAS)


@pytest.mark.parametrize("mask_error_details", [False, True])
async def test_a_missing_renderer_is_an_internal_error(
    fastmcp_errors, monkeypatch, mask_error_details
):
    """The helper refuses a model without a renderer at registration; should
    one still be missing when the tool runs, the call fails as op-mcp's fault,
    not the caller's (ADR 0002, #275)."""
    import openproject_mcp.registry as registry

    # The fallback render() runs for a model with no renderer of its own.
    monkeypatch.setattr(registry, "render", registry.render.dispatch(object))
    for mode in ERAS:
        app = ra.app(mask_error_details=mask_error_details)
        async with Client(app, mode=mode) as client:
            result = await client.call_tool(
                "get_sample", {"sample_id": 7}, raise_on_error=False
            )
        assert result.is_error
        assert result.structured_content is None
        assert result.content[0].text == (
            "Internal error: Failed to get sample #7: no renderer for Sample"
        )
    assert [r.getMessage() for r in fastmcp_errors] == [
        "Error calling tool 'get_sample'"
    ] * len(ERAS)


def test_a_tool_must_return_str_or_a_result_model():
    async def counts() -> int:
        """Doc."""
        return 1

    with pytest.raises(TypeError, match="or str; its annotation says <class 'int'>"):
        Area("x", "X").tool(annotations=READ_ONLY)(counts)

    async def page() -> Page:
        """Doc."""
        raise AssertionError

    with pytest.raises(TypeError, match="Page has no renderer"):
        Area("x", "X").tool(annotations=READ_ONLY)(page)

    async def nothing():
        """Doc."""

    with pytest.raises(TypeError, match="its annotation says nothing"):
        Area("x", "X").tool(annotations=READ_ONLY)(nothing)


def test_a_model_without_a_renderer_is_refused_at_registration():
    class Orphan(ResultModel):
        """No renderer."""

        ref: Ref | None = Field(description="A reference.")

    async def orphan() -> Orphan:
        """Doc."""
        raise AssertionError

    area = Area("x", "X")
    with pytest.raises(TypeError, match="Orphan has no renderer"):
        area.tool(annotations=READ_ONLY)(orphan)
    assert area.tools == []
