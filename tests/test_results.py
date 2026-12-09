"""The result models follow the conventions of ADR 0002, part 5, and the
rules of their hidden fields (ADR 0004). Network-free.

The published schema is checked per tool in tests/test_tool_contract.py;
these tests check what the schema can't show: the constructs banned in
``results/`` because they make the payload differ from what the model
validated, or from the names the schema publishes, and the hidden fields
(``Field(exclude=True)``): what they are, and that no schema lists them.
"""

import ast
from pathlib import Path

import pytest
from output_contract import SNAKE_CASE, schema_of
from pydantic import PlainSerializer
from result_samples import hidden_fields, result_models

import openproject_mcp.results as results
from openproject_mcp.results import ResultModel
from openproject_mcp.results.news import NewsItem, UpdatedNews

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


# Every hidden field, by the model that declares it, and its kind (ADR 0004,
# D1): "flag", a presentation flag; "sent", a value OpenProject sent, in the
# form the Markdown prints it; "echoed", a value the call gave that the
# Markdown echoes. Each needs a reviewer's check that the payload carries the
# same fact in its own form. The "sent" and "echoed" entries are added only by
# an area's migration (#277); after #277's closing pull request they may only
# be removed (ADR 0004, D3). Flags may still be added.
HIDDEN = {
    # sprints (#277 area 6): the defining project's link, whose title the
    # sprint lines print, an undisclosed project's included; list_sprints'
    # text echoes the call's project and status (#277, Q1 (a)), which the
    # parity check lists as a gap (ADR 0006, Q4).
    "sprints.SprintItem.project_link": "sent",
    "sprints.SprintList.project_id_given": "echoed",
    "sprints.SprintList.status_given": "echoed",
    "news.NewsItem.project_link": "sent",
    "news.NewsItem.author_link": "sent",
    "news.NewsItem.created_at_text": "sent",
    # get_work_package_allowed_values' text echoes the changes the call
    # proposed: the type, the status and the project to move to (#277, Q1 (a)
    # hides them); the parity check lists the echo as a gap (ADR 0006, Q4).
    "work_packages.AllowedValuesReport.type_id_given": "echoed",
    "work_packages.AllowedValuesReport.status_id_given": "echoed",
    "work_packages.AllowedValuesReport.project_id_given": "echoed",
    # The links of a field's value, as 1.x printed them: "? (ID:
    # summarized_costs_by_type)" for costsByType (OpenProject 15-16) and the
    # undisclosed URN's title, which the reference (Ref, id null) can't hold.
    "work_packages.AllowedField.current_link": "sent",
    "work_packages.AllowedField.proposed_link": "sent",
}
KINDS = {"flag", "sent", "echoed"}
NOT_SENT = "Not sent."


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
async def test_hidden_fields_are_not_published(model):
    """The schema a client lists for the model has exactly its fields that
    aren't ``exclude=True``, and none of the fields ``HIDDEN`` lists for it,
    declared or inherited (ADR 0004, G1). The second check doesn't read
    ``exclude``, so it fails if a listed field loses it. Nested models are
    checked as models of their own."""
    published = {name for name, f in model.model_fields.items() if not f.exclude}
    hidden = listed_hidden(model)
    assert hidden <= set(model.model_fields), f"{model.__name__}: HIDDEN is stale"
    schema = await schema_of(model)
    assert schema is not None
    leaked = hidden & set(schema["properties"])
    assert not leaked, f"{model.__name__}: hidden fields in the schema: {leaked}"
    assert set(schema["properties"]) == published


def listed_hidden(model: type[ResultModel]) -> set[str]:
    """The names of the fields ``HIDDEN`` lists for ``model`` or a class it
    inherits from."""
    prefix = results.__name__ + "."
    owners = {
        f"{cls.__module__.removeprefix(prefix)}.{cls.__qualname__}"
        for cls in model.__mro__
    }
    return {
        name
        for owner, _, name in (where.rpartition(".") for where in HIDDEN)
        if owner in owners
    }


def test_the_listed_hidden_fields_are_found():
    """``listed_hidden`` finds a hidden field where it is inherited too."""
    assert {"project_link", "created_at_text"} <= listed_hidden(UpdatedNews)


def test_hidden_fields_are_listed():
    """Every hidden field is in ``HIDDEN`` with its kind, has no default, so
    a mapper that forgets it fails (G4), and says "Not sent." (G6), which no
    published field says."""
    found = hidden_fields()
    assert sorted(found) == sorted(HIDDEN), (
        "a hidden field needs a reviewed entry in HIDDEN (ADR 0004, D1 and D3)"
    )
    for where, field in found.items():
        assert HIDDEN[where] in KINDS, f"{where}: kind {HIDDEN[where]!r}"
        assert field.exclude is True, f"{where}: hidden other than by exclude=True"
        assert field.is_required(), f"{where}: has a default; the mapper fills it"
        assert (field.description or "").endswith(NOT_SENT), (
            f"{where}: the description doesn't end with {NOT_SENT!r}"
        )
    sent_said_not_sent = [
        f"{model.__name__}.{name}"
        for model in MODELS
        for name, field in model.model_fields.items()
        if not field.exclude and (field.description or "").endswith(NOT_SENT)
    ]
    assert sent_said_not_sent == [], f"published, yet described {NOT_SENT!r}"


def test_the_hidden_fields_are_found():
    """``hidden_fields`` names a field where it is declared, not where it is
    inherited (NewsEntry, CreatedNews, UpdatedNews inherit NewsItem's)."""
    found = hidden_fields()
    assert "news.NewsItem.project_link" in found
    assert "news.NewsEntry.project_link" not in found
    assert "news.CreatedNews.project_link" not in found


BANNED_NAMES = {
    "PrivateAttr",  # hidden values are Field(exclude=True) only (ADR 0004, G1)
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
    "exclude_if",  # hidden values are Field(exclude=True) only (ADR 0004, G1)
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
            "    _y: int = PrivateAttr(default=0)",
            "    z: int = Field(exclude_if=lambda v: v, description='z')",
            "m = M.model_construct(x=1)",
            "'model_construct, alias= in a string is fine'",
        ]
    )
    assert banned_constructs(source) == [
        "1: PlainSerializer",
        "3: extra=",
        "3: serialize_by_alias=",
        "4: alias=",
        "5: PrivateAttr",
        "6: exclude_if=",
        "7: model_construct",
    ]


def test_no_banned_construct_in_the_sources():
    found = [
        f"{path.name}:{line}"
        for path in sorted(RESULTS.rglob("*.py"))
        for line in banned_constructs(path.read_text())
    ]
    assert found == []
