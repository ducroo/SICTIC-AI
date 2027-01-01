"""The skill table matches the code and drives every way to start a skill."""

import asyncio
import importlib
import inspect
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
from unittest.mock import AsyncMock, Mock

import pytest
from click import unstyle
from typer.main import get_command
from typer.testing import CliRunner

from lib.infrastructure.errors import InputError
from skills.harness.harness import HarnessUsageError, build_registry, execute_command
from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import SkillSpec

SKILLS_ROOT = Path(__file__).resolve().parents[2] / "skills"
# Workflow parameters that only Python callers use.
PYTHON_ONLY = {
    "import_companyresearch": {"storage", "adapter"},
    "person_profile": {"include_dataset_context"},
    "suggested_startups": {"dossier"},
}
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


def test_every_skill_is_in_the_table():
    skills = {path.parent.name for path in SKILLS_ROOT.glob("*/SKILL.md")}
    assert set(SKILL_REGISTRY) == skills
    assert all(spec.summary for spec in SKILL_REGISTRY.values())


@pytest.mark.parametrize("name", [name for name, spec in SKILL_REGISTRY.items() if spec.func is not None])
def test_entry_runs_the_workflow_named_after_the_skill(name):
    workflow = SKILL_REGISTRY[name].load()
    assert workflow.__name__ == name
    assert workflow.__module__.startswith(f"skills.{name}")


@pytest.mark.parametrize("name", SKILL_REGISTRY)
def test_only_bulk_refresh_skills_have_bulk_refresh_settings(name):
    spec = SKILL_REGISTRY[name]
    assert spec.bulk_refresh == bool(spec.domains)
    if spec.bulk_refresh:
        # Bulk refresh passes the dataset as the only argument.
        inspect.signature(spec.load()).bind("example")
    else:
        assert not (spec.depends_on or spec.mandatory_stages or spec.excluded_mandatory_stages or spec.prepares_sources)


@each_declared
def test_declared_inputs_match_the_workflow_signature(name):
    """The workflow uses the same parameter names as the command line."""
    spec = DECLARED[name]
    parameters = inspect.signature(spec.load()).parameters
    declared = {item.name for item in spec.inputs}
    assert set(parameters) - declared == PYTHON_ONLY.get(name, set())
    assert declared <= set(parameters)

    # Required inputs are passed by position, so they come first and in order.
    required = [item.name for item in spec.inputs if item.required]
    assert required == list(parameters)[:len(required)]
    for item in spec.inputs:
        default = parameters[item.name].default
        assert item.required == (default is inspect.Parameter.empty), item.name
        if not item.required:
            assert item.default == default, item.name


@pytest.mark.parametrize("name,command,function", [
    ("startup_website_import", None, "startup_website_import"),
    ("bulk_refresh", None, "bulk_refresh"),
    ("ranking", None, "ranking_persons"),
    ("linkedin_maintenance", "import", "import_profiles"),
    ("dossier_maintenance", "delete", "delete_dataset_index"),
    ("dossier_maintenance", "migrate-startup-dossiers", "migrate_startup_dossiers"),
])
def test_own_command_lines_use_the_parameter_names_of_their_function(name, command, function):
    module = importlib.import_module(f"skills.{name}.__main__")
    cli = get_command(module.app)
    if command:
        cli = cli.commands[command]
    # An option is known by its first spelling, the others are aliases.
    names = {item.opts[0].removeprefix("--").replace("-", "_") for item in cli.params}
    names -= {"install_completion", "show_completion"}
    if name == "ranking":
        names.remove("target")  # Selects the function.
    assert names <= set(inspect.signature(getattr(module, function)).parameters)


@each_declared
def test_harness_shows_the_table_entry(name):
    spec = DECLARED[name]
    command = build_registry().get(f"/{name}")
    if not spec.harness:
        assert command is None
        return
    assert command.description == spec.description
    for item in spec.inputs:
        assert item.name.replace("_", "-") in command.usage.replace("_", "-")


@each_declared
def test_cli_accepts_the_inputs_in_the_table(name):
    command = get_command(importlib.import_module(f"skills.{name}.__main__").app)
    if hasattr(command, "commands"):
        command = command.commands["build" if name == "captable_build" else "run"]
    accepted = {option for parameter in command.params for option in parameter.opts}
    for item in DECLARED[name].inputs:
        assert set(item.flags) <= accepted or item.name in accepted, item.name


def test_side_effects_are_shown_before_a_skill_runs():
    assert "Side effects: emails" in SKILL_REGISTRY["application_feedback"].description
    app = importlib.import_module("skills.application_feedback.__main__").app
    assert "Side effects: emails" in " ".join(CliRunner().invoke(app, ["--help"]).output.split())
    assert "Side effects: orders company research" in build_registry()["/import_companyresearch"].description


def test_reading_the_table_does_not_import_the_workflows():
    code = (
        "import sys; import skills.harness.harness as harness; harness.build_registry(); "
        "print([name for name in harness.SKILL_REGISTRY if f'skills.{name}.{name}' in sys.modules and name != 'harness'])"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=SKILLS_ROOT.parent, capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "[]"


@pytest.mark.parametrize("name", ["expert_search", "potential_investors"])
@pytest.mark.parametrize("options,include,exclude,top_k", [
    ([], None, None, 16),
    (["--include", ""], None, None, 16),
    (["--include", "Jane Doe, , John Doe", "--exclude", "a@example.com", "--top-k", "3"],
     ["Jane Doe", "John Doe"], ["a@example.com"], 3),
])
@pytest.mark.asyncio
async def test_harness_passes_every_option(workflow, name, options, include, exclude, top_k):
    mock = workflow(name)
    await execute_command([f"/{name}", "Example One", *options])
    mock.assert_awaited_once_with("Example One", **{
        "include": include, "exclude": exclude, "top_k": top_k, "force_refresh": False,
    })


@pytest.mark.parametrize("arguments", [
    ["DemoDay", "--description", "Backing biotech founders"],
    ["--description", "Backing biotech founders", "DemoDay"],
])
@pytest.mark.asyncio
async def test_advocates_accepts_the_event_before_or_after_the_description(workflow, arguments):
    mock = workflow("advocates")
    await execute_command(["/advocates", *arguments])
    assert mock.await_args.args == ("DemoDay", "Backing biotech founders")


@each_declared
def test_an_option_cannot_take_the_value_given_by_position(name):
    inputs = DECLARED[name].inputs
    if any(item.by_position for item in inputs):
        assert not [item.name for item in inputs if item.words and not item.by_position]


@pytest.mark.parametrize("name", ["expert_search", "potential_investors"])
@pytest.mark.parametrize("flags", [
    ("--startup", "--include", "--exclude", "--top-k"), ("-s", "-i", "-x", "-k"),
])
def test_cli_keeps_its_options(workflow, name, flags):
    mock = workflow(name)
    startup, include, exclude, top_k = flags
    app = importlib.import_module(f"skills.{name}.__main__").app
    result = CliRunner().invoke(app, [
        startup, "Example One", include, "Jane Doe, John Doe", exclude, "a@example.com", top_k, "3",
    ])
    assert result.exit_code == 0, result.output
    mock.assert_awaited_once_with("Example One", **{
        "include": ["Jane Doe", "John Doe"],
        "exclude": ["a@example.com"], "top_k": 3, "force_refresh": False,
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


@pytest.mark.parametrize("blank", ["", "  ", ","])
@pytest.mark.parametrize("name,before,option", [
    ("person_profile", ["--dataset", "members"], "--persons"),
    ("suggested_startups", ["--startups", "a"], "--investors"),
    ("suggested_startups", [], "--startups"),
])
@pytest.mark.asyncio
async def test_blank_names_never_select_everyone(workflow, name, before, option, blank):
    mock = workflow(name)
    app = importlib.import_module(f"skills.{name}.__main__").app
    assert CliRunner().invoke(app, [*before, option, blank]).exit_code == 2
    with pytest.raises(HarnessUsageError):
        await execute_command([f"/{name}", *(["members", blank] if name == "person_profile" else [*before, option, blank])])
    mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_suggested_startups_needs_named_startups(workflow):
    mock = workflow("suggested_startups")
    app = importlib.import_module("skills.suggested_startups.__main__").app
    result = CliRunner().invoke(app, ["--include", "Jane Doe"])
    assert result.exit_code == 2
    assert "--startups" in unstyle(result.output)  # GitHub colours the output
    with pytest.raises(HarnessUsageError, match="--startups"):
        await execute_command('/suggested_startups --include "Jane Doe"')
    mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_max_startups_below_one_never_starts_the_workflow(workflow):
    mock = workflow("suggested_startups")
    app = importlib.import_module("skills.suggested_startups.__main__").app
    assert CliRunner().invoke(app, ["--startups", "a", "--max-startups", "0"]).exit_code == 2
    with pytest.raises(HarnessUsageError, match="must be at least 1"):
        await execute_command("/suggested_startups --startups a --max-startups 0")
    mock.assert_not_awaited()


def test_cli_reports_a_failed_workflow(workflow):
    workflow("expert_search").side_effect = RuntimeError("fixture failure")
    app = importlib.import_module("skills.expert_search.__main__").app
    result = CliRunner().invoke(app, ["--startup", "Example One"])
    assert result.exit_code == 1
    assert "Execution failed: fixture failure" in result.output


@each_declared
def test_every_entry_point_reports_input_that_the_workflow_rejects(monkeypatch, workflow, name):
    spec = DECLARED[name]
    if name in {"startup_profile", "dealum_import"}:
        pytest.skip("Its own command line handles several startups and their exit codes.")
    mock = workflow(name)
    mock.side_effect = InputError("invalid value")
    options = [part for item in spec.inputs if item.required or item.explicit for part in (item.flags[0], "example")]
    arguments = [part for item in spec.inputs if item.required or item.explicit
                 for part in (["example"] if item.by_position else [item.flags[0], "example"])]
    module = importlib.import_module(f"skills.{name}.__main__")
    if hasattr(module, name):  # Imported by name in a separate command line.
        monkeypatch.setattr(module, name, mock)
    app = module.app
    command = get_command(app)
    subcommand = [next(n for n in ("build", "run") if n in command.commands)] if hasattr(command, "commands") else []
    result = CliRunner().invoke(app, [*subcommand, *options])
    assert result.exit_code == 2, result.output
    assert "invalid value" in result.output
    if spec.harness:
        with pytest.raises(HarnessUsageError, match="invalid value"):
            asyncio.run(execute_command([f"/{name}", *arguments]))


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
        await bulk.bulk_refresh(dossiers="example", skills=skills)
    resolve.assert_not_called()
