"""Structure of the split client (issue #35). Network-free."""

import inspect
import pkgutil

import pytest
from aioresponses import aioresponses

import openproject_mcp.api as api
from openproject_mcp.api.projects import ProjectsGateway
from openproject_mcp.api.transport import Transport, normalize_collection
from openproject_mcp.client import OpenProjectClient


@pytest.mark.parametrize(
    "response,elements",
    [
        ({}, []),
        ({"_embedded": None}, []),
        ({"_embedded": {}}, []),
        ({"_embedded": {"elements": [1, 2]}}, [1, 2]),
    ],
)
def test_normalize_collection(response, elements):
    assert normalize_collection(response)["_embedded"]["elements"] == elements


def _gateways():
    for info in pkgutil.iter_modules(api.__path__):
        module = __import__(f"openproject_mcp.api.{info.name}", fromlist=["*"])
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if (
                issubclass(cls, Transport)
                and cls is not Transport
                and cls.__module__ == module.__name__
            ):
                yield cls


def test_every_gateway_method_is_on_the_client():
    gateways = list(_gateways())
    assert len(gateways) == 11
    for gateway in gateways:
        assert issubclass(OpenProjectClient, gateway), gateway.__name__
        for name, _ in inspect.getmembers(gateway, inspect.isfunction):
            assert getattr(OpenProjectClient, name) is getattr(gateway, name), (
                gateway.__name__,
                name,
            )


async def test_a_gateway_works_on_its_own():
    with aioresponses() as http:
        http.get(
            "https://op.test/api/v3/projects/98", payload={"id": 98, "name": "CS Tasks"}
        )
        async with ProjectsGateway("https://op.test", "k") as projects:
            assert (await projects.get_project(98))["name"] == "CS Tasks"
