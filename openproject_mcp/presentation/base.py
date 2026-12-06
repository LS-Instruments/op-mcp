"""``render``: the Markdown text of a result model."""

from functools import singledispatch

from openproject_mcp.results import ResultModel


@singledispatch
def render(result: ResultModel) -> str:
    """The Markdown text of ``result``, the text block a tool returns next to
    the model's JSON dump. A pure function of the model: the text holds no
    fact the model's published fields lack, except as ADR 0004 allows
    (ADR 0002, part 1).

    Each result model a tool returns has one renderer, registered with
    ``@render.register`` in the presentation module of its area.
    """
    raise TypeError(f"no renderer for {type(result).__name__}")


def has_renderer(model: type) -> bool:
    """Whether ``render`` has a renderer of its own for ``model`` (or for a
    base class of it other than ``object``)."""
    return render.dispatch(model) is not render.dispatch(object)
