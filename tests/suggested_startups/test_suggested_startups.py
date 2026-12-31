from __future__ import annotations

from importlib import import_module

import pytest

from lib.datasets.paths import dataset_location_for_domain, list_dataset_names
from lib.datasets.state import activate_dataset
from lib.insights import InsightFile
from lib.people.model import Person
from lib.storage import get_storage
from skills.bulk_refresh.bulk_refresh import _select_skills
from skills.suggested_startups import inputs


def test_skill_config_key_includes_shared_ranking_configuration():
    config = {
        "suggested_startups": {
            "suggested_startups_prompt": "Assess {{investor_profile}}",
        },
        "ranking_top_k": {"ranking_instructions": "rank-v1"},
        "ranking_rationale": {"rationale_instructions": "explain-v1"},
        "structured_output": {"json_response_instructions": "json-v1"},
    }

    first = inputs.load_skill_config(config)
    config["ranking_top_k"]["ranking_instructions"] = "rank-v2"
    second = inputs.load_skill_config(config)
    config["structured_output"]["json_response_instructions"] = "json-v2"
    third = inputs.load_skill_config(config)

    assert first.key != second.key
    assert second.key != third.key


def test_default_investors_preserve_canonical_people(monkeypatch):
    roster = [
        Person(full_name="Zakery Sample", linkedin_id="zakery-s-12345678"),
        Person(full_name="Agnes Exemple", linkedin_id="agnes-exemple-muster"),
    ]
    monkeypatch.setattr(inputs, "persons_in_dataset", lambda _dataset: roster)

    assert inputs._resolve_investors("sictic-members", None) == roster


def test_default_investors_skip_people_without_linkedin_id(
    monkeypatch,
    caplog,
):
    roster = [
        Person(full_name="Known Person", linkedin_id="known-person"),
        Person(full_name="Incomplete Person"),
    ]
    monkeypatch.setattr(inputs, "persons_in_dataset", lambda _dataset: roster)

    assert inputs._resolve_investors("sictic-members", None) == [roster[0]]
    assert "Skipping 1 persons without a LinkedIn ID" in caplog.text


def test_requested_investor_resolves_to_canonical_person(monkeypatch):
    canonical = Person(
        full_name="Lucas du Bois de Monte",
        linkedin_id="lucasduboisdemonte",
    )
    monkeypatch.setattr(
        inputs,
        "persons_in_dataset",
        lambda _dataset: [canonical],
    )

    assert inputs._resolve_investors(
        "sictic-members",
        ["Lucas du Bois de Monte"],
    ) == [canonical]


@pytest.mark.asyncio
async def test_load_startup_profiles_preserves_requested_order(monkeypatch):
    profiles = [
        InsightFile("beta", "startup_profile", "manual"),
        InsightFile("alpha", "startup_profile", "manual"),
    ]

    def selected(*_args, **_kwargs):
        return profiles

    monkeypatch.setattr(inputs, "select_insights", selected)

    result = await inputs.load_startup_profiles(["alpha", "beta"])

    assert [profile.dataset for profile in result] == ["alpha", "beta"]


@pytest.mark.asyncio
async def test_load_startup_profiles_rejects_missing_profile(monkeypatch):
    def selected(*_args, **_kwargs):
        return [InsightFile("alpha", "startup_profile", "manual")]

    monkeypatch.setattr(inputs, "select_insights", selected)

    with pytest.raises(
        ValueError,
        match="No stored startup profile available for: beta",
    ):
        await inputs.load_startup_profiles(["alpha", "beta"])


@pytest.mark.asyncio
async def test_reports_keep_linkedin_identity_for_same_names_and_name_edits(
    mock_env, monkeypatch,
):
    module = import_module("skills.suggested_startups.suggested_startups")
    people = [
        Person(full_name="Alex Smith", linkedin_id="alex-smith-123"),
        Person(full_name="Alex Smith", linkedin_id="alex-smith-456"),
    ]
    monkeypatch.setattr(inputs, "persons_in_dataset", lambda _dataset: people)
    monkeypatch.setattr(module, "load_repository_config", lambda: {
        "suggested_startups": {"suggested_startups_prompt": "Fit {{investor_profile}}"},
        "ranking_top_k": {},
        "ranking_rationale": {},
        "structured_output": {},
    })
    location = dataset_location_for_domain("example-startup", "startups")
    get_storage().mkdir(location.raw_rel)
    InsightFile("example-startup", "startup_profile", "manual").save("Startup evidence")
    for person in people:
        InsightFile(
            "sictic-members", "person_profile", "manual",
            identifier=person.linkedin_id, subdir=True,
        ).save(f"Evidence for {person.linkedin_id}")

    async def report(name, profile, *_args):
        return f"# Suggestions for {name}\n\n{profile}"

    monkeypatch.setattr(module, "generate_report", report)

    results = await module.suggested_startups(startups=["example-startup"])

    assert [item.identifier for item in results] == [
        "alex-smith-123", "alex-smith-456",
    ]
    assert len({item.path for item in results}) == 2
    for person, insight in zip(people, results):
        assert insight.filename == f"{person.linkedin_id}-test_model-1b.md"
        assert insight.content() == (
            f"# Suggestions for Alex Smith\n\nEvidence for {person.linkedin_id}"
        )

    people[0].full_name = "Alexandra Smith"
    updated = await module.suggested_startups(startups=["example-startup"])

    assert [item.path for item in updated] == [item.path for item in results]
    assert "Suggestions for Alexandra Smith" in updated[0].content()


@pytest.fixture
def startup_dossiers(mock_env):
    """Startups with and without an active marker and a stored profile."""
    for name, active, profile in (
        ("active", True, True),
        ("active-no-profile", True, False),
        ("inactive", False, True),
        ("inactive-no-profile", False, False),
    ):
        get_storage().mkdir(dataset_location_for_domain(name, "startups").raw_rel)
        if active:
            activate_dataset(name)
        if profile:
            InsightFile(name, "startup_profile", "manual").save("Startup evidence")
    get_storage().mkdir(dataset_location_for_domain("sictic-members", "community").raw_rel)
    activate_dataset("sictic-members")


@pytest.mark.parametrize("requested,expected,skipped", [
    (None, ["active"], ["active-no-profile"]),
    (["all"], ["active", "inactive"], ["active-no-profile", "inactive-no-profile"]),
    (["ALL"], ["active", "inactive"], ["active-no-profile", "inactive-no-profile"]),
])
def test_unnamed_startups_need_a_stored_profile(startup_dossiers, caplog, requested, expected, skipped):
    available = sorted(list_dataset_names("startups"))

    assert inputs._resolve_startups(requested, available) == expected
    [warning] = [r.getMessage() for r in caplog.records if "without a stored startup profile" in r.getMessage()]
    assert warning.endswith(": " + ", ".join(skipped))


@pytest.mark.asyncio
async def test_named_startups_include_inactive_ones_and_need_a_profile(startup_dossiers):
    named = inputs._resolve_startups(["inactive", "inactive-no-profile"], [])

    assert named == ["inactive", "inactive-no-profile"]
    with pytest.raises(ValueError, match="No stored startup profile available for: inactive-no-profile"):
        await inputs.load_startup_profiles(named)


def test_no_active_startup_selects_nothing(mock_env):
    assert inputs._resolve_startups(None, []) == []


def test_bulk_refresh_never_runs_the_skill():
    assert "suggested_startups" not in _select_skills("all")
    with pytest.raises(ValueError, match="not allowed in bulk refresh: suggested_startups"):
        _select_skills("suggested_startups")
