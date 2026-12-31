"""A skill definition matches its workflow and drives every way to start it."""

import importlib
import inspect
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from typer.testing import CliRunner

from skills.harness.harness import HarnessUsageError, build_registry, execute_command
from skills.skill_registry import SKILL_REGISTRY

SKILLS_ROOT = Path(__file__).resolve().parents[2] / "skills"
DEFINITIONS = {
    path.parent.name: importlib.import_module(f"skills.{path.parent.name}.definition").DEFINITION
    for path in sorted(SKILLS_ROOT.glob("*/definition.py"))
}
each_definition = pytest.mark.parametrize("name", DEFINITIONS)


@pytest.fixture
def workflow(monkeypatch):
    """Replace a skill's workflow with a mock that records its arguments."""
    def replace(name):
        module, function = DEFINITIONS[name].run.split(":")
        mock = AsyncMock(return_value=[])
        monkeypatch.setattr(importlib.import_module(module), function, mock)
        return mock
    return replace


@each_definition
def test_definition_matches_the_workflow_signature(name):
    definition = DEFINITIONS[name]
    assert definition.name == name
    parameters = inspect.signature(definition.load()).parameters
    declared = {item.parameter: item for item in definition.inputs}

    assert set(declared) == set(parameters)
    for key, item in declared.items():
        default = parameters[key].default
        assert item.required == (default is inspect.Parameter.empty), key
        if not item.required:
            assert item.default == default, key


@each_definition
def test_harness_and_bulk_refresh_use_the_definition(name):
    definition = DEFINITIONS[name]
    command = build_registry()[f"/{name}"]
    assert (command.usage, command.description) == (definition.usage, definition.summary)

    if definition.domains:
        spec = SKILL_REGISTRY[name]
        assert spec.func is definition.load()
        assert (spec.domains, spec.depends_on) == (definition.domains, definition.depends_on)


@pytest.mark.parametrize("name,people", [("expert_search", "experts"), ("potential_investors", "investors")])
@pytest.mark.parametrize("options,include,exclude,top_k", [
    ([], None, None, 16),
    (["--include", ""], None, None, 16),
    (["--include", "Jane Doe, , John Doe", "--exclude", "a@example.com", "--top-k", "3"],
     ["Jane Doe", "John Doe"], ["a@example.com"], 3),
])
@pytest.mark.asyncio
async def test_harness_passes_every_option(workflow, name, people, options, include, exclude, top_k):
    mock = workflow(name)
    await execute_command([f"/{name}", "Example One", *options])
    mock.assert_awaited_once_with(**{
        "startup_name": "Example One", f"target_{people}": include, f"exclude_{people}": exclude, "top_k": top_k,
    })


@pytest.mark.parametrize("name,people", [("expert_search", "experts"), ("potential_investors", "investors")])
@pytest.mark.parametrize("flags", [
    ("--startup", "--include", "--exclude", "--top-k"), ("-s", "-i", "-x", "-k"),
])
def test_cli_keeps_its_options(workflow, name, people, flags):
    mock = workflow(name)
    startup, include, exclude, top_k = flags
    app = importlib.import_module(f"skills.{name}.__main__").app
    result = CliRunner().invoke(app, [
        startup, "Example One", include, "Jane Doe, John Doe", exclude, "a@example.com", top_k, "3",
    ])
    assert result.exit_code == 0, result.output
    mock.assert_awaited_once_with(**{
        "startup_name": "Example One", f"target_{people}": ["Jane Doe", "John Doe"],
        f"exclude_{people}": ["a@example.com"], "top_k": 3,
    })


@pytest.mark.parametrize("options", [["--include", ","], ["--top-k", "many"], ["--unknown", "x"]])
@pytest.mark.asyncio
async def test_invalid_input_never_starts_the_workflow(workflow, options):
    mock = workflow("expert_search")
    with pytest.raises(HarnessUsageError, match="Usage: /expert_search <startup>"):
        await execute_command(["/expert_search", "Example One", *options])

    app = importlib.import_module("skills.expert_search.__main__").app
    assert CliRunner().invoke(app, ["--startup", "Example One", *options]).exit_code == 2
    mock.assert_not_awaited()


def test_cli_reports_a_failed_workflow(workflow):
    workflow("expert_search").side_effect = RuntimeError("fixture failure")
    app = importlib.import_module("skills.expert_search.__main__").app
    result = CliRunner().invoke(app, ["--startup", "Example One"])
    assert result.exit_code == 1
    assert "Execution failed: fixture failure" in result.output
