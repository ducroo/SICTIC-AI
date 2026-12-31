from __future__ import annotations

import importlib

import pytest
import typer
from typer.testing import CliRunner

from lib.cli import run_command


class _Logger:
    def __init__(self):
        self.messages: list[str] = []

    def error(self, message: str) -> None:
        self.messages.append(message)


def test_run_command_supports_sync_and_async_actions():
    async def async_action():
        return "async"

    logger = _Logger()

    assert run_command(lambda: "sync", logger=logger) == "sync"
    assert run_command(async_action, logger=logger) == "async"
    assert logger.messages == []


def test_run_command_reports_errors_consistently(capsys):
    logger = _Logger()

    with pytest.raises(typer.Exit) as raised:
        run_command(
            lambda: (_ for _ in ()).throw(ValueError("bad input")),
            logger=logger,
            error_prefix="Execution failed",
        )

    assert raised.value.exit_code == 1
    assert logger.messages == ["Execution failed: bad input"]
    assert "Execution failed: bad input" in capsys.readouterr().err


@pytest.mark.parametrize(
    "module_name",
    [
        "skills.advocates.__main__",
        "skills.bulk_refresh.__main__",
        "skills.captable_analysis.__main__",
        "skills.captable.__main__",
        "skills.captable_build.__main__",
        "skills.cla_review.__main__",
        "skills.submission_ready.__main__",
        "skills.dataset_chat.__main__",
        "skills.dossier_maintenance.__main__",
        "skills.deep_dive_invitation.__main__",
        "skills.dd_checks.__main__",
        "skills.dd_priorities.__main__",
        "skills.dealum_import.__main__",
        "skills.expert_search.__main__",
        "skills.harness.__main__",
        "skills.investor_profile.__main__",
        "skills.linkedin_maintenance.__main__",
        "skills.llm_chat.__main__",
        "skills.member_preferences.__main__",
        "skills.person_profile.__main__",
        "skills.pitch_deck_review.__main__",
        "skills.potential_investors.__main__",
        "skills.ranking.__main__",
        "skills.sha_review.__main__",
        "skills.startup_profile.__main__",
        "skills.startup_traction.__main__",
        "skills.startup_website_import.__main__",
        "skills.suggested_startups.__main__",
        "skills.team_profile.__main__",
        "skills.team_profile_revised.__main__",
    ],
)
def test_typer_entrypoint_renders_help(module_name):
    module = importlib.import_module(module_name)

    result = CliRunner().invoke(module.app, ["--help"])

    assert result.exit_code == 0
    assert "Usage:" in result.output


def test_person_profile_cli_accepts_comma_separated_people(monkeypatch):
    module = importlib.import_module("skills.person_profile.__main__")
    captured = {}

    async def fake_person_profile(dataset_name, *, names, force_refresh):
        captured["dataset_name"] = dataset_name
        captured["names"] = names
        return []

    monkeypatch.setattr(importlib.import_module("skills.person_profile.person_profile"), "person_profile", fake_person_profile)

    result = CliRunner().invoke(
        module.app,
        [
            "--dataset",
            "sictic-members",
            "--person",
            "Thomas Dübendorfer, , Bolko Hohaus",
        ],
    )

    assert result.exit_code == 0
    assert captured == {
        "dataset_name": "sictic-members",
        "names": ["Thomas Dübendorfer", "Bolko Hohaus"],
    }


def test_bulk_refresh_cli_uses_plural_scope_options(monkeypatch):
    module = importlib.import_module("skills.bulk_refresh.__main__")
    captured = {}

    async def fake_bulk_refresh(*, datasets, skills, exclude=None):
        captured["datasets"] = datasets
        captured["skills"] = skills
        captured["exclude"] = exclude

    monkeypatch.setattr(module, "bulk_refresh", fake_bulk_refresh)

    result = CliRunner().invoke(
        module.app,
        [
            "--datasets",
            "avientus,miraex",
            "--skills",
            "sha_review,dd_checks",
        ],
    )

    assert result.exit_code == 0
    assert captured == {
        "datasets": "avientus,miraex",
        "skills": "sha_review,dd_checks",
        "exclude": None,
    }


def test_bulk_refresh_cli_forwards_exclude_without_dataset_selector(monkeypatch):
    module = importlib.import_module("skills.bulk_refresh.__main__")
    captured = {}

    async def fake_bulk_refresh(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(module, "bulk_refresh", fake_bulk_refresh)
    result = CliRunner().invoke(module.app, ["--exclude", "sictic-members,ovomind", "--skills", "persons_in_dataset"])
    assert result.exit_code == 0
    assert captured == {"datasets": None, "skills": "persons_in_dataset", "exclude": "sictic-members,ovomind"}


def test_suggested_startups_cli_accepts_comma_separated_investors(monkeypatch):
    module = importlib.import_module("skills.suggested_startups.__main__")
    captured = {}

    async def fake_suggested_startups(*, startups, investors, max_startups):
        captured["startups"] = startups
        captured["investors"] = investors
        captured["max_startups"] = max_startups
        return []

    monkeypatch.setattr(importlib.import_module("skills.suggested_startups.suggested_startups"), "suggested_startups", fake_suggested_startups)

    result = CliRunner().invoke(
        module.app,
        [
            "--investor",
            "Lucas du Croo de Jongh, , Bolko Hohaus",
            "--max-startups",
            "10",
        ],
    )

    assert result.exit_code == 0
    assert captured == {
        "startups": None,
        "investors": ["Lucas du Croo de Jongh", "Bolko Hohaus"],
        "max_startups": 10,
    }


def test_deep_dive_invitation_cli_accepts_plural_contact_options(monkeypatch):
    module = importlib.import_module("skills.deep_dive_invitation.__main__")
    captured = {}

    async def fake_deep_dive_invitation(startup, founders, investors, *, force_refresh):
        captured["startup"] = startup
        captured["founders"] = founders
        captured["investors"] = investors
        return []

    monkeypatch.setattr(importlib.import_module("skills.deep_dive_invitation.deep_dive_invitation"), "deep_dive_invitation", fake_deep_dive_invitation)

    result = CliRunner().invoke(
        module.app,
        [
            "--startup",
            "Example Startup",
            "--founders",
            "Jane Founder <jane@example.com>, John Founder",
            "--investors",
            "member@example.com, FONGIT",
        ],
    )

    assert result.exit_code == 0
    assert captured["startup"] == "Example Startup"
    assert [person.full_name for person in captured["founders"]] == [
        "Jane Founder",
        "John Founder",
    ]
    assert captured["founders"][0].email_addresses == ["jane@example.com"]
    assert [person.display_name for person in captured["investors"]] == [
        "member@example.com",
        "FONGIT",
    ]


def test_startup_profile_cli_accepts_comma_separated_startups(monkeypatch):
    module = importlib.import_module("skills.startup_profile.__main__")
    captured = []

    async def fake_startup_profile(startup, *, force_refresh):
        captured.append(startup)
        return []

    monkeypatch.setattr(module, "startup_profile", fake_startup_profile)

    result = CliRunner().invoke(
        module.app,
        ["--startup", "Avientus, , DAAV"],
    )

    assert result.exit_code == 0
    assert captured == ["Avientus", "DAAV"]


def test_startup_profile_cli_continues_after_startup_failure(monkeypatch):
    module = importlib.import_module("skills.startup_profile.__main__")
    captured = []

    async def fake_startup_profile(startup, *, force_refresh):
        captured.append(startup)
        if startup == "Scanvio":
            raise RuntimeError("dataset sync timed out")
        return []

    monkeypatch.setattr(module, "startup_profile", fake_startup_profile)

    result = CliRunner().invoke(
        module.app,
        ["--startup", "Scanvio, Unisers"],
    )

    assert captured == ["Scanvio", "Unisers"]
    assert result.exit_code == 1
    assert "Failed startups:" in result.output
    assert "Scanvio: dataset sync timed out" in result.output
