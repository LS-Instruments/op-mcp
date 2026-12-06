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
from output_contract import closed, schema_of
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


@pytest.fixture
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


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: type(s).__name__)
async def test_a_sample_payload_has_only_published_keys(sample, op_mcp_schemas):
    """The dump validates against its schema with every object closed: no
    hidden value, nor any other key the schema doesn't list, is sent at any
    depth (ADR 0004, G2)."""
    model = type(sample)
    schema = op_mcp_schemas.get(model) or await schema_of(model)
    Draft202012Validator(closed(schema)).validate(sample.model_dump(mode="json"))


def test_a_closed_schema_rejects_a_key_it_doesnt_list():
    schema = {
        "type": "object",
        "properties": {
            "project": {
                "anyOf": [
                    {"type": "object", "properties": {"id": {"type": "integer"}}},
                    {"type": "null"},
                ]
            }
        },
    }
    payload = {"project": {"id": 1, "href": "/api/v3/projects/1"}}
    assert Draft202012Validator(schema).is_valid(payload), "published: open"
    [error] = Draft202012Validator(closed(schema)).iter_errors(payload)
    assert list(error.path) == ["project"]
    assert any("'href' was unexpected" in e.message for e in error.context)
    assert "additionalProperties" not in schema, "the original stays open"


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
