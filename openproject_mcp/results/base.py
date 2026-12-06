"""The base of every result model, and the models every tool shares (ADR 0002,
part 4; D3).

``Ref``, ``Page`` and ``Notice`` are frozen with 2.0.0 like the tools' own
models: a breaking change to one of them is a breaking change to every tool
that uses it. ``SentLink`` is not part of the contract: it is only ever in a
hidden field, for the Markdown.
"""

from pydantic import BaseModel, ConfigDict, Field


class ResultModel(BaseModel):
    """The base of every op-mcp result model.

    - Frozen: a result is what the mapper built, and nothing changes it on the
      way to the client.
    - Every field is required in the published schema, defaults included
      (``json_schema_serialization_defaults_required``): op-mcp always sends
      every field, and absence is ``null`` (lists are ``[]``).
    - Open: never ``extra="forbid"``, so the schema has no
      ``additionalProperties: false`` and a field added later doesn't break a
      client that validates against an older listing.

    Not allowed in a result model (ADR 0002, part 5): ``alias``,
    ``serialization_alias`` and ``serialize_by_alias``; ``model_construct``;
    field or model serializers and ``PlainSerializer``. They make the payload
    differ from what the model validated, or from the names the schema
    publishes (``tests/test_results.py``).
    """

    model_config = ConfigDict(
        frozen=True,
        json_schema_serialization_defaults_required=True,
    )


class Ref(ResultModel):
    """A linked resource. The field holding it is null when there is none (no
    assignee, a top-level project)."""

    id: int | None = Field(
        description="The resource's ID; null when the API key can't see the resource."
    )
    name: str | None = Field(
        description="Its name, as OpenProject shows it; null when OpenProject "
        "doesn't send one."
    )


class SentLink(ResultModel):
    """A HAL link as OpenProject sent it, for the Markdown only.

    A result keeps one in a hidden field (``Field(exclude=True)``) when its
    Markdown prints the link's href or title, so the text stays the one the
    tool wrote before it returned a result model, byte for byte (maintainer
    decision of 2026-12-06 on #277). It is never in the payload or the
    schema: the payload's references are ``Ref``.
    """

    href: str | None = Field(
        description="The link's href; null when OpenProject sends none."
    )
    title: str | None = Field(
        description="The link's title; null when the link has none."
    )


class Page(ResultModel):
    """Where the items of a list sit in the whole list, and how to get the
    next ones."""

    offset: int = Field(description="0-based index of the first item returned.")
    count: int = Field(description="Number of items returned.")
    total: int | None = Field(
        description="Number of items in the whole list (a lower bound when "
        "total_exact is false)."
    )
    total_exact: bool = Field(
        description="false when total is a lower bound: op-mcp stopped counting "
        "before the end of the list."
    )
    next_offset: int | None = Field(
        description="The offset to pass for the next page; null when there is "
        "no next page."
    )
    truncated: bool = Field(
        description="true when op-mcp stopped at its safety limit: there are "
        "more items that this call can't return. Narrow the filters to see them."
    )


class Notice(ResultModel):
    """Something the caller should know about the answer: advice, or why a
    result is partial."""

    code: str = Field(
        description="What the notice is about, as a stable snake_case code. "
        "New codes may be added."
    )
    field: str | None = Field(
        description="The parameter or result field it is about; null when it "
        "is about the whole answer."
    )
    message: str = Field(
        description="What happened and what to do about it, in a sentence. "
        "The wording may change."
    )
