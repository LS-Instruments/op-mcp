"""Every result model has a sample, which renders and validates against the
output schema its tool lists (ADR 0002, part 6). Network-free.

The schema is the one clients see: the listing of the tool that returns the
model, or, for a model no tool returns itself (``Ref``, ``Page``,
``Notice``), the schema fastmcp lists for a tool that would. The validator is
jsonschema's Draft202012Validator, the one the MCP SDK client uses for a
schema without ``$schema``.
"""

import inspect

import pytest
import result_area as ra
from fastmcp import Client, FastMCP
from jsonschema import Draft202012Validator
from output_contract import schema_of
from result_samples import SAMPLES, result_models

import openproject_mcp.server as server
from openproject_mcp.presentation import has_renderer, render


async def _listed(app: FastMCP) -> dict[type, dict]:
    """The output schema each result model is listed with, by model."""
    async with Client(app) as client:
        listed = {tool.name: tool.output_schema for tool in await client.list_tools()}
    schemas = {}
    for tool in await app.list_tools():
        returns = inspect.signature(tool.fn).return_annotation
        if listed.get(tool.name):
            schemas[returns] = listed[tool.name]
    return schemas


@pytest.fixture(scope="module")
async def op_mcp_schemas():
    return await _listed(server.create_server(client=object()))


def test_every_result_model_has_a_sample():
    sampled = {type(sample) for sample in SAMPLES}
    missing = [m.__name__ for m in result_models() if m not in sampled]
    assert missing == [], "add a sample to tests/result_samples.py"


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: type(s).__name__)
async def test_a_sample_validates_against_its_schema(sample, op_mcp_schemas):
    model = type(sample)
    schema = op_mcp_schemas.get(model) or await schema_of(model)
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(sample.model_dump(mode="json"))
    if model in op_mcp_schemas or has_renderer(model):
        assert render(sample).strip()


async def test_the_test_areas_samples_validate_against_its_listing():
    """The same checks, through tools that return the samples' models."""
    schemas = await _listed(ra.app())
    for sample in (ra.SAMPLE, ra.SAMPLE_LIST):
        Draft202012Validator(schemas[type(sample)]).validate(
            sample.model_dump(mode="json")
        )
        assert render(sample).strip()


def test_a_sample_that_breaks_its_schema_fails():
    schema = {
        "type": "object",
        "properties": {"id": {"type": "integer"}},
        "required": ["id"],
    }
    errors = list(Draft202012Validator(schema).iter_errors({"id": None}))
    assert [e.message for e in errors] == ["None is not of type 'integer'"]
