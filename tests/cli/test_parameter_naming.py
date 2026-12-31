"""Canonical CLI names and legacy aliases preserve workflow inputs."""

import asyncio
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from typer.main import get_command
from typer.testing import CliRunner

from skills.harness.harness import HarnessUsageError, dispatch_command, execute_command, help_text
from skills.skill_registry import SKILL_REGISTRY


@pytest.mark.parametrize("legacy", [False, True], ids=["canonical", "legacy"])
@pytest.mark.parametrize(
    "skill,canonical,old,expected_args,expected_kwargs",
    [
        (
            "investor_profile",
            ["--dossier", "members", "--persons", "Jane Doe, John Doe"],
            ["--source-dataset", "members", "--person", "Jane Doe, John Doe"],
            (),
            {"source_dataset": "members", "names": ["Jane Doe", "John Doe"]},
        ),
        (
            "person_profile",
            ["--dossier", "members", "--include", "Jane Doe, John Doe"],
            ["--dataset", "members", "--person", "Jane Doe, John Doe"],
            ("members",),
            {"names": ["Jane Doe", "John Doe"], "force_refresh": False},
        ),
        (
            "suggested_startups",
            ["--include", "Jane Doe, John Doe", "--startups", "a", "--startups", "b", "--top-k", "3"],
            ["--investor", "Jane Doe, John Doe", "--startups", "a", "--startups", "b", "--max-startups", "3"],
            (),
            {"startups": ["a", "b"], "investors": ["Jane Doe", "John Doe"], "max_startups": 3},
        ),
        (
            "submission_ready",
            ["--startups", "Example One", "--startups", "Example Two"],
            ["--startup", "Example One", "--startup", "Example Two"],
            (),
            {"startups": ["Example One", "Example Two"], "force_refresh": False},
        ),
        ("team_profile_revised", ["--startup", "Example One"], ["--dataset", "Example One"], ("Example One",), {"force_refresh": False}),
        ("sha_review", ["--startup", "Example One"], ["--dataset", "Example One"], ("Example One",), {"force_refresh": False}),
        (
            "cla_review",
            ["--startup", "Example One", "--document", "legal/ts.md", "--ticket", "25000", "--force-refresh"],
            ["--dataset", "Example One", "--document", "legal/ts.md", "--ticket", "25000", "--fresh"],
            ("Example One",),
            {"document": "legal/ts.md", "ticket": 25000.0, "force_refresh": True},
        ),
    ],
)
def test_selectors_preserve_python_calls(
    monkeypatch, legacy, skill, canonical, old, expected_args, expected_kwargs,
):
    module = importlib.import_module(f"skills.{skill}.__main__")
    workflow = AsyncMock(return_value=[])
    monkeypatch.setattr(importlib.import_module(f"skills.{skill}.{skill}"), skill, workflow)

    result = CliRunner().invoke(module.app, old if legacy else canonical)

    assert result.exit_code == 0, result.output
    workflow.assert_awaited_once_with(*expected_args, **expected_kwargs)


@pytest.mark.parametrize("option", ["--startups", "--startup"])
def test_startup_profile_batch_keeps_order_and_failure_behavior(monkeypatch, option):
    module = importlib.import_module("skills.startup_profile.__main__")
    workflow = AsyncMock(side_effect=[RuntimeError("fixture failure"), []])
    monkeypatch.setattr(module, "startup_profile", workflow)

    result = CliRunner().invoke(
        module.app,
        [option, "Example One, , Example Two"],
    )

    assert result.exit_code == 1
    assert "fixture failure" in result.output
    assert [call.args for call in workflow.await_args_list] == [
        ("Example One",),
        ("Example Two",),
    ]


@pytest.mark.parametrize("option", ["--dossiers", "--dossier", "-d", "--datasets", "--dataset"])
@pytest.mark.parametrize(
    "command,operation",
    [("activate", "activate_dataset_marker"), ("archive", "archive_dataset_marker"), ("rebuild-index", "rebuild_dataset_index")],
)
def test_maintenance_batch_selectors_keep_scope_and_sync(monkeypatch, option, command, operation):
    module = importlib.import_module("skills.dossier_maintenance.__main__")
    workflow = Mock(side_effect=lambda dataset: SimpleNamespace(
        dataset=dataset, collection="fixture", collection_deleted=True, documents_reset=2,
    ))
    sync = AsyncMock(return_value=[])
    monkeypatch.setattr(module, operation, workflow)
    monkeypatch.setattr(module, "sync_datasets", sync)

    result = CliRunner().invoke(module.app, [command, option, "a, , b"])

    assert result.exit_code == 0, result.output
    assert [call.args for call in workflow.call_args_list] == [("a",), ("b",)]
    if command == "rebuild-index":
        sync.assert_awaited_once_with(["a", "b"], raise_on_error=True)
    else:
        sync.assert_not_awaited()


@pytest.mark.parametrize("option", ["--source-dossiers", "--source-datasets", "--source-dataset"])
def test_source_and_target_roles_remain_distinct(monkeypatch, option):
    module = importlib.import_module("skills.dossier_maintenance.__main__")
    workflow = AsyncMock(return_value=[])
    monkeypatch.setattr(module, "dataset_from_insight", workflow)

    result = CliRunner().invoke(module.app, [
        "dataset-from-insight", "--target-dossier", "output",
        option, "a,b", "--skill", "person_profile", "--dry-run",
    ])

    assert result.exit_code == 0, result.output
    workflow.assert_awaited_once_with("output", ["a", "b"], "person_profile", dry_run=True)


@pytest.mark.parametrize("option", ["--dossier", "--dataset"])
def test_delete_remains_a_single_dossier_operation(monkeypatch, option):
    module = importlib.import_module("skills.dossier_maintenance.__main__")
    workflow = Mock(return_value=[])
    monkeypatch.setattr(module, "delete_dataset_index", workflow)

    result = CliRunner().invoke(module.app, ["delete", option, "a"])
    assert result.exit_code == 0, result.output
    workflow.assert_called_once_with("a", None)
    workflow.reset_mock()

    result = CliRunner().invoke(module.app, ["delete", "--dossiers", "a,b"])
    assert result.exit_code == 2
    workflow.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("option", ["--dossier", "--dataset", "--source-dataset"])
async def test_harness_investor_dossier_aliases(monkeypatch, option):
    module = importlib.import_module("skills.investor_profile.investor_profile")
    workflow = AsyncMock(return_value=[])
    monkeypatch.setattr(module, "investor_profile", workflow)

    await dispatch_command(["/investor_profile", option, "Example Members"])

    workflow.assert_awaited_once_with(source_dataset="Example Members", names=None)


@pytest.mark.asyncio
@pytest.mark.parametrize("option", ["--include", "--investors", "--investor"])
async def test_harness_investor_list_aliases(monkeypatch, option):
    module = importlib.import_module("skills.suggested_startups.suggested_startups")
    workflow = AsyncMock(return_value=[])
    monkeypatch.setattr(module, "suggested_startups", workflow)

    await dispatch_command([
        "/suggested_startups", "--startups", "a,b", option, "Jane Doe, John Doe",
    ])

    workflow.assert_awaited_once_with(
        startups=["a", "b"], investors=["Jane Doe", "John Doe"], max_startups=16,
    )


@pytest.mark.parametrize(
    "skill,subcommand,argument,metavar",
    [
        ("dealum_import", None, "startup", "STARTUPS"),
        ("startup_website_import", None, "startup_name", "STARTUP"),
        ("dossier_maintenance", "create", "startup_name", "STARTUP"),
        ("dataset_chat", "search", "dataset_name", "DOSSIER"),
        ("dataset_chat", "chat", "dataset_name", "DOSSIER"),
        ("dataset_chat", "chat", "questions", "QUESTION"),
        ("dataset_chat", "sync", "dataset_names", "DOSSIERS..."),
    ],
)
def test_positional_labels_express_subject_and_cardinality(skill, subcommand, argument, metavar):
    module = importlib.import_module(f"skills.{skill}.__main__")
    command = get_command(module.app)
    if subcommand:
        command = command.commands[subcommand]
    parameter = next(item for item in command.params if item.name == argument)
    assert parameter.metavar == metavar


def test_harness_help_advertises_canonical_selectors():
    text = help_text()
    assert "/investor_profile [--dossier dossier]" in text
    assert "/suggested_startups [--startups a,b] [--include x,y] [--top-k n]" in text
    assert "/person_profile <dossier> --include names|all" in text
    assert "/sha_review <startup>" in text
    assert "/submission_ready [startups ...]" in text
    assert "--dataset" not in text
    assert "--source-dataset" not in text
    assert "--max-startups" not in text
    assert "--investor " not in text


def _workflow(monkeypatch, skill):
    workflow = AsyncMock(return_value=[])
    monkeypatch.setattr(importlib.import_module(f"skills.{skill}.{skill}"), skill, workflow)
    return workflow


@pytest.mark.parametrize("arguments,names", [
    (["--include", "all"], None),
    (["-i", "ALL"], None),
    (["--include", "Jane Doe, John Doe"], ["Jane Doe", "John Doe"]),
    (["--persons", "Jane Doe"], ["Jane Doe"]),
])
def test_person_profile_is_the_same_in_the_harness_and_the_cli(monkeypatch, arguments, names):
    workflow = _workflow(monkeypatch, "person_profile")
    app = importlib.import_module("skills.person_profile.__main__").app
    result = CliRunner().invoke(app, ["-d", "members", *arguments])
    assert result.exit_code == 0, result.output
    asyncio.run(execute_command(["/person_profile", "members", *arguments]))
    asyncio.run(execute_command(["/person_profile", *arguments, "members"]))
    assert workflow.await_count == 3
    for call in workflow.await_args_list:
        assert call.args == ("members",)
        assert call.kwargs == {"names": names, "force_refresh": False}


@pytest.mark.parametrize("arguments,message", [
    ([], "--include is required"),
    (["--include", "all, Jane Doe"], "either 'all' or names"),
    (["--include", ""], "needs at least one name"),
])
@pytest.mark.asyncio
async def test_person_profile_never_selects_everyone_by_accident(monkeypatch, arguments, message):
    workflow = _workflow(monkeypatch, "person_profile")
    app = importlib.import_module("skills.person_profile.__main__").app
    assert CliRunner().invoke(app, ["-d", "members", *arguments]).exit_code == 2
    with pytest.raises(HarnessUsageError, match=message):
        await execute_command(["/person_profile", "members", *arguments])
    workflow.assert_not_awaited()


@pytest.mark.asyncio
async def test_harness_person_profile_still_takes_names_without_the_option(monkeypatch):
    workflow = _workflow(monkeypatch, "person_profile")
    await execute_command("/person_profile members Jane Doe, John Doe")
    assert workflow.await_args.kwargs["names"] == ["Jane Doe", "John Doe"]
    with pytest.raises(HarnessUsageError, match="not both"):
        await execute_command("/person_profile members Jane --include John")


@pytest.mark.parametrize("skill,arguments,argument", [
    ("expert_search", ["example"], "target_experts"),
    ("potential_investors", ["example"], "target_investors"),
    ("advocates", ["event", "--description", "Panel"], "target_members"),
    ("suggested_startups", [], "investors"),
])
@pytest.mark.asyncio
async def test_include_all_ranks_everyone(monkeypatch, skill, arguments, argument):
    workflow = _workflow(monkeypatch, skill)
    await execute_command([f"/{skill}", *arguments, "--include", "all"])
    assert workflow.await_args.kwargs[argument] is None


def test_short_options_mean_the_same_everywhere():
    meanings = {"d": {"dossier"}, "i": {"include"}, "x": {"exclude"}, "k": {"top_k"}, "s": {"startup", "startups"}}
    for name, spec in SKILL_REGISTRY.items():
        for item in spec.inputs or ():
            if item.short in meanings:
                assert item.name in meanings[item.short], name


def test_older_maintenance_command_keeps_working():
    older = importlib.import_module("skills.dataset_maintenance.__main__")
    assert older.app is importlib.import_module("skills.dossier_maintenance.__main__").app


@pytest.mark.parametrize("option", ["--dossiers", "-d", "--datasets"])
def test_bulk_refresh_dossier_option(monkeypatch, option):
    module = importlib.import_module("skills.bulk_refresh.__main__")
    workflow = AsyncMock(return_value=None)
    monkeypatch.setattr(module, "bulk_refresh", workflow)
    assert CliRunner().invoke(module.app, [option, "a,b"]).exit_code == 0
    workflow.assert_awaited_once_with(datasets="a,b", skills=None, exclude=None)
