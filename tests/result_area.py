"""A test area whose tools return result models (ADR 0002), for the tests of
the rendering wrapper (``registry.Area.tool``), the output contract and the
samples. Not one of op-mcp's areas: no server lists these tools.
"""

from contextlib import asynccontextmanager
from datetime import date, datetime
from typing import Annotated

from fastmcp import FastMCP
from pydantic import Field

from openproject_mcp.params import READ_ONLY
from openproject_mcp.presentation import (
    notices_block,
    pagination_footer,
    render,
    yes_no,
)
from openproject_mcp.registry import Area
from openproject_mcp.results import Notice, Page, Ref, ResultModel
from openproject_mcp.tool_errors import ErrorCategories


class Sample(ResultModel):
    """A sample resource, with a field of each kind the conventions name."""

    id: int = Field(description="Sample ID.")
    name: str = Field(description="Its name.")
    owner: Ref | None = Field(description="Who owns it; null for nobody.")
    tags: list[str] = Field(description="Its tags; [] for none.")
    due_date: date | None = Field(description="When it is due; null when not set.")
    updated_at: datetime | None = Field(description="When it last changed.")
    spent_hours: float = Field(description="Time spent on it, in hours.")
    archived: bool = Field(description="Whether it is archived.")


class SampleList(ResultModel):
    """One page of samples."""

    items: list[Sample] = Field(description="The samples on this page.")
    page: Page = Field(description="Where this page sits in the whole list.")
    notices: list[Notice] = Field(description="What to know about this answer.")


class Unrenderable(ResultModel):
    """A result whose renderer fails."""

    value: int = Field(description="A value.")


@render.register
def _(result: Sample) -> str:
    owner = "nobody" if result.owner is None else result.owner.name or "Unknown"
    return (
        f"**Sample #{result.id}**: {result.name}\n"
        f"  Owner: {owner}\n"
        f"  Archived: {yes_no(result.archived)}\n"
    )


@render.register
def _(result: SampleList) -> str:
    text = f"✅ Found {result.page.count} sample(s):\n\n"
    text += "".join(render(sample) for sample in result.items)
    return (
        text + pagination_footer(result.page, "samples") + notices_block(result.notices)
    )


@render.register
def _(result: Unrenderable) -> str:
    raise KeyError("no such template")


SAMPLE = Sample(
    id=7,
    name="Seven",
    owner=Ref(id=3, name="Ada"),
    tags=["a", "b"],
    due_date=date(2026, 12, 24),
    updated_at=datetime(2026, 12, 6, 9, 30),
    spent_hours=1.5,
    archived=False,
)

SAMPLE_LIST = SampleList(
    items=[SAMPLE, SAMPLE.model_copy(update={"id": 8, "owner": None, "tags": []})],
    page=Page(
        offset=0, count=2, total=5, total_exact=True, next_offset=2, truncated=False
    ),
    notices=[Notice(code="scan_capped", field=None, message="Only some were checked.")],
)

AREA = Area("samples", "Samples")


@AREA.tool(annotations=READ_ONLY)
async def list_samples(
    offset: Annotated[int, Field(ge=0, description="0-based index of the first")] = 0,
) -> SampleList:
    """List the samples.

    Example:
        {"offset": 0}
    """
    return SAMPLE_LIST


@AREA.tool(annotations=READ_ONLY, failing="get sample #{sample_id}")
async def get_sample(
    sample_id: Annotated[int, Field(gt=0, description="Sample ID")],
) -> Sample:
    """Get one sample.

    Example:
        {"sample_id": 7}
    """
    if sample_id == 8:
        return Sample(**{**SAMPLE.model_dump(), "id": "eight"})  # fails to build
    return SAMPLE


@AREA.tool(annotations=READ_ONLY, failing="get sample #{sample_id}")
async def get_sample_text(
    sample_id: Annotated[int, Field(gt=0, description="Sample ID")],
) -> str:
    """Get one sample.

    Example:
        {"sample_id": 7}
    """
    return render(SAMPLE)


@AREA.tool(annotations=READ_ONLY)
async def render_failure() -> Unrenderable:
    """A tool whose result can't be rendered."""
    return Unrenderable(value=1)


@AREA.tool(annotations=READ_ONLY)
async def wrong_result() -> Sample:
    """A tool that returns another model than it says."""
    return SAMPLE_LIST  # type: ignore[return-value]


def app(**options) -> FastMCP:
    """A server with the test area, as create_server builds op-mcp's."""

    @asynccontextmanager
    async def lifespan(server):
        yield {"client": None}

    return FastMCP(
        "samples",
        providers=[AREA.provider()],
        middleware=[ErrorCategories()],
        lifespan=lifespan,
        **options,
    )
