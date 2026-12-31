"""`--force-refresh` regenerates the skill that is called, and nothing else."""

import importlib
import shlex
from unittest.mock import AsyncMock

import pytest

from lib.datasets.paths import dataset_location
from lib.datasets.source import parsed_filepath
from lib.insights import InsightFile
from lib.storage import get_storage
from skills.harness.harness import execute_command
from skills.skill_registry import SKILL_REGISTRY

COMMANDS = {
    "startup_profile": "/startup_profile example-startup",
    "startup_sector": "/startup_sector example-startup",
    "person_profile": '/person_profile sictic-members "Jane Doe"',
    "team_profile": "/team_profile example-startup",
    "team_profile_revised": "/team_profile_revised example-startup",
    "startup_traction": "/startup_traction example-startup",
    "dd_checks": "/dd_checks example-startup",
    "dd_priorities": "/dd_priorities example-startup",
    "sha_review": "/sha_review example-startup",
    "captable": "/captable example-startup",
    "cla_review": "/cla_review example-startup",
    "submission_ready": "/submission_ready example-startup",
    "expert_search": "/expert_search example-startup",
    "potential_investors": "/potential_investors example-startup",
    "deep_dive_invitation": "/deep_dive_invitation --startup example-startup",
    "pitch_deck_review": "/pitch_deck_review example-startup",
    "dataroom_review": "/dataroom_review example-startup",
}
# The workflow tests of these skills cover the option, because they need other fixtures.
TESTED_WITH_THE_WORKFLOW = {
    "captable_build": '/captable_build "Example One"',
    "persons_in_dataset": '/persons_in_dataset "Example One"',
    "recruiting": '/recruiting "Example One" --criteria "Job advert"',
}
# Skills with inputs that do not take the option, and why.
WITHOUT_OPTION = {
    "advocates": "always generates",
    "investor_profile": "always composes the current files",
    "suggested_startups": "always generates",
    "application_feedback": "sends email",
    "member_preferences": "saves no report",
    "dealum_import": "import",
    "import_companyresearch": "import",
}
# Files of another skill that a skill writes itself: the DD agent saves both reports.
ALSO_WRITES = {"dd_checks": {"dd_priorities"}}


@pytest.fixture
def saves(mocked_skill_boundaries, monkeypatch):
    """Record the generated files that a run saves, with verifiable source revisions."""
    saved = []
    save = InsightFile.save

    def recording_save(insight, content):
        save(insight, content)
        if insight.refreshed and insight.model != "manual":
            saved.append(insight)

    monkeypatch.setattr(InsightFile, "save", recording_save)
    monkeypatch.setattr(
        InsightFile, "_dataset_revisions", lambda self, missing=None: dict.fromkeys(self.source_datasets, "1"),
    )
    return saved


def _prepare(name):
    storage = get_storage()
    if name == "dd_checks":
        # The shared fixture has a manual report, which dd_priorities needs.
        storage.remove(InsightFile("example-startup", "dd_checks", "manual").path)
    if name == "submission_ready":
        location = dataset_location("example-startup")
        source = "dealum/2026-10-29/application.md"
        storage.write_text(f"{location.raw_rel}/{source}", "# Application\n")
        storage.write_text(parsed_filepath(location.parsed_rel, source), "# Application\n")


def _own(name, saved):
    allowed = {name, "batch_audit", *ALSO_WRITES.get(name, ())}
    return sorted((insight.skill, insight.identifier or "") for insight in saved if insight.skill in allowed)


def test_every_skill_with_inputs_has_the_option_or_a_reason():
    declared = {name for name, spec in SKILL_REGISTRY.items() if spec.inputs is not None}
    with_option = {
        name for name in declared
        if any(item.name == "force_refresh" for item in SKILL_REGISTRY[name].declared_inputs())
    }
    assert with_option == COMMANDS.keys() | TESTED_WITH_THE_WORKFLOW.keys()
    assert declared - with_option == WITHOUT_OPTION.keys()


@pytest.mark.parametrize("name", COMMANDS)
@pytest.mark.asyncio
async def test_option_regenerates_the_called_skill_only(name, saves):
    _prepare(name)
    await execute_command(COMMANDS[name])
    generated = _own(name, saves)
    assert name in {skill for skill, _identifier in generated}

    saves.clear()
    await execute_command(COMMANDS[name])
    assert saves == [], "An unchanged run reuses the stored files."

    await execute_command(f"{COMMANDS[name]} --force-refresh")
    assert _own(name, saves) == generated
    assert len(saves) == len(generated), "The option must not regenerate prerequisites."


# A screening is saved in a new folder per run; only its audit can be manual.
@pytest.mark.parametrize("name", [name for name in COMMANDS if name != "submission_ready"])
@pytest.mark.asyncio
async def test_option_keeps_a_manual_report(name, saves):
    _prepare(name)
    await execute_command(COMMANDS[name])
    report = [insight for insight in saves if insight.skill == name][-1]
    manual = InsightFile(
        report.dataset, name, "manual", identifier=report.identifier, subdir=report.subdir, extension=report.extension,
    )
    manual.save(report.content())
    before = manual.content()

    saves.clear()
    output = await execute_command(f"{COMMANDS[name]} --force-refresh")
    assert manual.path in output
    assert manual.content() == before
    assert report.path not in [insight.path for insight in saves]


@pytest.mark.parametrize("name", [*COMMANDS, *TESTED_WITH_THE_WORKFLOW])
@pytest.mark.asyncio
async def test_harness_takes_the_option_before_or_after_the_other_arguments(monkeypatch, name):
    module, function = SKILL_REGISTRY[name].func.split(":")
    workflow = AsyncMock(return_value=[])
    monkeypatch.setattr(importlib.import_module(module), function, workflow)
    command, *arguments = shlex.split((COMMANDS | TESTED_WITH_THE_WORKFLOW)[name])

    await execute_command([command, *arguments])
    await execute_command([command, "--force-refresh", *arguments])
    await execute_command([command, *arguments, "--force-refresh"])

    without, first, last = workflow.await_args_list
    assert without.kwargs["force_refresh"] is False
    assert first == last
    assert first.args == without.args
    assert first.kwargs == without.kwargs | {"force_refresh": True}


@pytest.mark.parametrize("name", ["captable_build", "cla_review"])
@pytest.mark.asyncio
async def test_fresh_keeps_working(monkeypatch, name):
    module, function = SKILL_REGISTRY[name].func.split(":")
    workflow = AsyncMock(return_value=[])
    monkeypatch.setattr(importlib.import_module(module), function, workflow)
    await execute_command([f"/{name}", "Example One", "--fresh"])
    assert workflow.await_args.kwargs["force_refresh"] is True


@pytest.mark.asyncio
async def test_agent_priorities_are_regenerated_with_the_checks_only(saves):
    _prepare("dd_checks")
    await execute_command(COMMANDS["dd_checks"])
    saves.clear()
    with pytest.raises(Exception, match="dd_checks with --force-refresh"):
        await execute_command("/dd_priorities example-startup --force-refresh")
    assert saves == []


# Skills whose checklist audits come from `batch_audit`; the agents save only finished audits.
AUDIT_SKILLS = ["team_profile_revised", "sha_review", "cla_review", "pitch_deck_review", "dataroom_review"]


@pytest.mark.parametrize("name", AUDIT_SKILLS)
@pytest.mark.asyncio
async def test_failed_check_leaves_the_stored_files_in_use(name, saves, monkeypatch):
    _prepare(name)
    await execute_command(COMMANDS[name])
    stored = {insight.path: insight.content() for insight in saves}

    engine = importlib.import_module("lib.batch_audit.engine")
    working, calls = engine.dataset_chat_json, []

    async def one_timeout(*args, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise TimeoutError("model timed out")
        return await working(*args, **kwargs)

    monkeypatch.setattr(engine, "dataset_chat_json", one_timeout)
    with pytest.raises(Exception, match="model timed out.*was kept"):
        await execute_command(f"{COMMANDS[name]} --force-refresh")
    audits = [path for path in stored if "/batch_audit/" in path]
    assert audits
    for path in stored:
        content = get_storage().read_text(path)
        assert "model timed out" not in content
        if path not in audits:
            assert content == stored[path]

    saves.clear()
    await execute_command(COMMANDS[name])
    assert saves == [], "The stored files are still reusable."


@pytest.mark.parametrize("option", ["", " --force-refresh"])
@pytest.mark.asyncio
async def test_failed_cv_search_keeps_the_team_profile(saves, monkeypatch, option):
    module = importlib.import_module("skills.team_profile.team_profile")
    await execute_command(COMMANDS["team_profile"])
    [report] = [insight for insight in saves if insight.skill == "team_profile"]
    before = report.content()
    # The documents changed, so a normal run generates the report again as well.
    monkeypatch.setattr(InsightFile, "_dataset_revisions", lambda self, missing=None: dict.fromkeys(self.source_datasets, "2"))
    monkeypatch.setattr(module, "dataset_search", AsyncMock(side_effect=RuntimeError("search down")))
    monkeypatch.setattr(module, "generate_markdown", AsyncMock(return_value="Weaker report"))
    with pytest.raises(Exception, match="search down.*was kept"):
        await execute_command(f"{COMMANDS['team_profile']}{option}")
    assert report.content() == before
