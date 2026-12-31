"""The skill table matches the code and drives every way to start a skill."""

import importlib
import inspect
from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest
from typer.testing import CliRunner

from skills.harness.harness import HarnessUsageError, build_registry, execute_command
from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import SkillSpec

DECLARED = {name: spec for name, spec in SKILL_REGISTRY.items() if spec.inputs is not None}
each_declared = pytest.mark.parametrize("name", DECLARED)


@pytest.fixture
def workflow(monkeypatch):
    """Replace a skill's workflow with a mock that records its arguments."""
    def replace(name):
        module, function = SKILL_REGISTRY[name].func.split(":")
        mock = AsyncMock(return_value=[])
        monkeypatch.setattr(importlib.import_module(module), function, mock)
        return mock
    return replace


def test_trial_skills_declare_their_inputs():
    assert {"expert_search", "potential_investors"} <= set(DECLARED)


@pytest.mark.parametrize("name", SKILL_REGISTRY)
def test_entry_runs_the_workflow_named_after_the_skill(name):
    workflow = SKILL_REGISTRY[name].load()
    assert workflow.__name__ == name
    assert workflow.__module__.startswith(f"skills.{name}")
    if SKILL_REGISTRY[name].bulk_refresh:
        # Bulk refresh passes the dataset as the only argument.
        inspect.signature(workflow).bind("example")


@each_declared
def test_declared_inputs_match_the_workflow_signature(name):
    spec = DECLARED[name]
    parameters = inspect.signature(spec.load()).parameters
    declared = {item.parameter: item for item in spec.inputs}

    assert set(declared) == set(parameters)
    for key, item in declared.items():
        default = parameters[key].default
        assert item.required == (default is inspect.Parameter.empty), key
        if not item.required:
            assert item.default == default, key


@each_declared
def test_harness_and_cli_show_the_table_entry(name):
    spec = DECLARED[name]
    assert spec.summary
    command = build_registry()[f"/{name}"]
    assert command.description == spec.summary

    app = importlib.import_module(f"skills.{name}.__main__").app
    [cli_command] = app.registered_commands
    assert app.info.help == spec.summary
    assert set(inspect.signature(cli_command.callback).parameters) == {item.name for item in spec.inputs}
    for item in spec.inputs:
        assert (f"<{item.name}>" if item.required else item.option) in command.usage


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


@pytest.mark.parametrize("options", [["--include", ","], ["--top-k", "many"], ["--top-k", "0"], ["--top-k", "-1"], ["--unknown", "x"]])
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


def test_bulk_refresh_leaves_out_skills_that_do_not_allow_it(monkeypatch):
    bulk = importlib.import_module("skills.bulk_refresh.bulk_refresh")
    blocked = SkillSpec(
        func="skills.example:example", domains=frozenset({"startups"}),
        mandatory_stages=frozenset({"*"}), bulk_refresh=False,
    )
    monkeypatch.setitem(SKILL_REGISTRY, "example", blocked)
    scope = bulk._DatasetScope(("acme",), {"acme": "startups"}, {"acme": "Pitched @ SICTIC"})

    for skills in (None, "all"):
        available, planned, _ = bulk._plan_jobs(scope, skills)
        assert planned
        assert ("acme", "example") not in available | planned
    with pytest.raises(ValueError, match="not allowed in bulk refresh: example"):
        bulk._plan_jobs(scope, "example")


@pytest.mark.parametrize("skills", [None, "all", "startup_profile"])
@pytest.mark.asyncio
async def test_bulk_refresh_refuses_a_prerequisite_that_does_not_allow_it(monkeypatch, skills):
    bulk = importlib.import_module("skills.bulk_refresh.bulk_refresh")
    monkeypatch.setitem(SKILL_REGISTRY, "startup_sector", replace(SKILL_REGISTRY["startup_sector"], bulk_refresh=False))
    resolve = Mock()
    monkeypatch.setattr(bulk, "_resolve_targets", resolve)

    with pytest.raises(ValueError, match="startup_profile depends on startup_sector"):
        await bulk.bulk_refresh(datasets="example", skills=skills)
    resolve.assert_not_called()
