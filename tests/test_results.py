"""The result models follow the conventions of ADR 0002, part 5. Network-free.

The published schema is checked per tool in tests/test_tool_contract.py;
these tests check what the schema can't show: the constructs banned in
``results/`` because they make the payload differ from what the model
validated, or from the names the schema publishes.
"""

import ast
from pathlib import Path

import pytest
from output_contract import SNAKE_CASE
from pydantic import PlainSerializer
from result_samples import result_models

import openproject_mcp.results as results
from openproject_mcp.results import ResultModel
from openproject_mcp.results.news import NewsItem

RESULTS = Path(results.__file__).parent


MODELS = result_models()


def test_the_shared_models_are_found():
    names = {model.__name__ for model in MODELS}
    assert {"Ref", "Page", "Notice"} <= names


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_a_result_model_keeps_the_base_configuration(model):
    config = model.model_config
    assert config.get("frozen") is True
    assert config.get("json_schema_serialization_defaults_required") is True
    assert config.get("extra") != "forbid", "results stay open objects"
    assert not config.get("serialize_by_alias")
    assert config.get("alias_generator") is None


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_every_field_is_described_snake_case_and_unaliased(model):
    assert model.__doc__ and model.__doc__ is not ResultModel.__doc__, (
        f"{model.__name__} needs a docstring of its own"
    )
    for name, field in model.model_fields.items():
        where = f"{model.__name__}.{name}"
        assert SNAKE_CASE.match(name), f"{where}: not snake_case"
        assert field.description, f"{where}: no description"
        assert field.alias is None, f"{where}: alias"
        assert field.serialization_alias is None, f"{where}: serialization_alias"
        assert not any(isinstance(m, PlainSerializer) for m in field.metadata), (
            f"{where}: PlainSerializer"
        )


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_no_serializers(model):
    decorators = model.__pydantic_decorators__
    assert not decorators.field_serializers, model.__name__
    assert not decorators.model_serializers, model.__name__


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_a_sent_link_is_only_in_a_hidden_field(model):
    """A ``SentLink`` holds hrefs and titles for the Markdown only (#277):
    a field that holds one is left out of the payload and the schema."""
    for name, field in model.model_fields.items():
        if "SentLink" in str(field.annotation):
            assert field.exclude, f"{model.__name__}.{name}: not exclude=True"


def test_the_sent_link_check_sees_a_sent_link():
    """The check above recognises the annotation of a hidden link."""
    assert "SentLink" in str(NewsItem.model_fields["project_link"].annotation)


BANNED_NAMES = {
    "model_construct",
    "field_serializer",
    "model_serializer",
    "PlainSerializer",
}
BANNED_KEYWORDS = {
    "alias",
    "serialization_alias",
    "serialize_by_alias",
    "alias_generator",
}


def banned_constructs(source: str) -> list[str]:
    """The banned names and keyword arguments in ``source``, with their line
    (strings and comments don't count)."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.keyword):
            forbid = (
                isinstance(node.value, ast.Constant) and node.value.value == "forbid"
            )
            if node.arg in BANNED_KEYWORDS or (node.arg == "extra" and forbid):
                found.append(f"{node.lineno}: {node.arg}=")
            continue
        if isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.Attribute):
            name = node.attr
        elif isinstance(node, ast.alias):
            name = node.name
        else:
            continue
        if name in BANNED_NAMES:
            found.append(f"{node.lineno}: {name}")
    return sorted(found)


def test_the_scan_finds_banned_constructs():
    source = "\n".join(
        [
            "from pydantic import PlainSerializer",
            "class M(ResultModel):",
            "    model_config = ConfigDict(extra='forbid', serialize_by_alias=True)",
            "    x: int = Field(alias='X', description='x')",
            "m = M.model_construct(x=1)",
            "'model_construct, alias= in a string is fine'",
        ]
    )
    assert banned_constructs(source) == [
        "1: PlainSerializer",
        "3: extra=",
        "3: serialize_by_alias=",
        "4: alias=",
        "5: model_construct",
    ]


def test_no_banned_construct_in_the_sources():
    found = [
        f"{path.name}:{line}"
        for path in sorted(RESULTS.rglob("*.py"))
        for line in banned_constructs(path.read_text())
    ]
    assert found == []
