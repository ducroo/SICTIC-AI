"""Collection checkpoints use accepted provider jobs and preserve bulk scope."""

import importlib
import json
from collections import Counter
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from lib.datasets.paths import dataset_location_for_domain
from lib.storage import get_storage
from skills.bulk_refresh import acquisition
from skills.skill_registry import SkillSpec

bulk = importlib.import_module("skills.bulk_refresh.bulk_refresh")


def dossier(name, domain="community"):
    location = dataset_location_for_domain(name, domain)
    get_storage().mkdir(location.raw_rel)
    return location


def profile(location, identity):
    get_storage().write_text(
        f"{location.raw_rel}/linkedin/{identity}.json",
        json.dumps({"publicIdentifier": identity, "fullName": identity.title()}),
    )


def scope(monkeypatch, domains, *, errors=None):
    monkeypatch.setattr(bulk, "_resolve_targets", lambda *args, **kwargs: (
        bulk._DatasetScope(tuple(domains), domains), errors or {},
    ))


@pytest.mark.asyncio
async def test_completed_sources_are_ingested_before_insights_and_late_profiles_before_profiling(
    mock_env, monkeypatch,
):
    locations = {name: dossier(name, "startups") for name in ("alpha", "beta")}
    scope(monkeypatch, {name: "startups" for name in locations})
    events = []
    collections = Counter()
    ingested = {}

    async def company(startups):
        assert set(startups) == set(locations)
        events.append("company")
        get_storage().write_text(f"{locations['alpha'].raw_rel}/companyresearch-ch/report.md", "Research")
        return [SimpleNamespace(startup="alpha", status="imported", error=None)]

    def linkedin(dataset):
        collections[dataset] += 1
        events.append(("collect", dataset, collections[dataset]))
        if collections[dataset] == 2:
            assert all(("discover", name) in events for name in locations)
        profile(locations[dataset], "early" if collections[dataset] == 1 else "late")
        return []

    async def sync(datasets, **kwargs):
        for dataset in datasets:
            events.append(("sync", dataset))
            ingested[dataset] = set(get_storage().list(f"{locations[dataset].raw_rel}/linkedin"))
        assert get_storage().exists(f"{locations['alpha'].raw_rel}/companyresearch-ch/report.md")

    async def discover(dataset):
        assert ingested[dataset] == {"early.json"}
        events.append(("discover", dataset))

    async def assess(dataset):
        assert ingested[dataset] == {"early.json", "late.json"}
        events.append(("profile", dataset))

    monkeypatch.setattr(acquisition, "collect_companyresearch", company)
    monkeypatch.setattr(acquisition, "LinkedInResolver", lambda name: SimpleNamespace(
        collect_pending_profiles=lambda: linkedin(name),
    ))
    monkeypatch.setattr(bulk, "sync_datasets", sync)
    monkeypatch.setattr(bulk, "SKILL_REGISTRY", {
        "persons_in_dataset": SkillSpec(discover, frozenset({"startups"})),
        "person_profile": SkillSpec(assess, frozenset({"startups"}), depends_on=("persons_in_dataset",)),
    })
    # The dependency expander reads the same registry object.
    monkeypatch.setattr("skills.skill_registry.SKILL_REGISTRY", bulk.SKILL_REGISTRY)

    await bulk.bulk_refresh(datasets="alpha,beta", skills="person_profile")

    assert events[0] == "company"
    for dataset in locations:
        assert events.index(("collect", dataset, 1)) < events.index(("sync", dataset))
        assert events.index(("discover", dataset)) < events.index(("collect", dataset, 2))
        assert events.index(("collect", dataset, 2)) < events.index(("profile", dataset))
    assert events.count("company") == 1
    assert collections == {"alpha": 2, "beta": 2}


@pytest.mark.asyncio
async def test_checkpoint_collects_only_healthy_selected_datasets(mock_env, monkeypatch):
    for name in ("selected", "broken", "excluded"):
        dossier(name, "startups")
    dossier("members")
    scope(monkeypatch, {"selected": "startups", "broken": "startups", "members": "community"},
          errors={"broken": "stage lookup failed"})
    company = AsyncMock(return_value=[])
    visited = []
    monkeypatch.setattr(acquisition, "collect_companyresearch", company)
    monkeypatch.setattr(acquisition, "LinkedInResolver", lambda name: SimpleNamespace(
        collect_pending_profiles=lambda: visited.append(name),
    ))
    monkeypatch.setattr(bulk, "sync_datasets", AsyncMock())
    monkeypatch.setattr(bulk, "SKILL_REGISTRY", {})

    with pytest.raises(bulk.BulkRefreshError):
        await bulk.bulk_refresh(datasets="selected,broken,members", skills="all")

    company.assert_awaited_once_with(["selected"])
    assert visited == ["selected", "members"]


@pytest.mark.asyncio
async def test_shared_linkedin_run_detects_writes_to_other_checkpoint_datasets(mock_env, monkeypatch):
    locations = {name: dossier(name) for name in ("one", "two")}
    company = AsyncMock(side_effect=AssertionError("LinkedIn checkpoint only"))

    def collect(name):
        if name == "one":
            profile(locations["two"], "jane")

    monkeypatch.setattr(acquisition, "collect_companyresearch", company)
    monkeypatch.setattr(acquisition, "LinkedInResolver", lambda name: SimpleNamespace(
        collect_pending_profiles=lambda: collect(name),
    ))

    changed, errors = await acquisition.collect_pending_sources(["one", "two"])

    assert changed == {"two"}
    assert errors == {}
    company.assert_not_awaited()


@pytest.mark.asyncio
async def test_unchanged_linkedin_profiles_do_not_trigger_second_ingestion(mock_env, monkeypatch):
    location = dossier("members")
    profile(location, "jane")
    scope(monkeypatch, {"members": "community"})
    sync = AsyncMock()
    monkeypatch.setattr(bulk, "sync_datasets", sync)
    monkeypatch.setattr(acquisition, "LinkedInResolver", lambda name: SimpleNamespace(
        collect_pending_profiles=lambda: profile(location, "jane"),
    ))
    monkeypatch.setattr(bulk, "SKILL_REGISTRY", {
        "persons_in_dataset": SkillSpec(AsyncMock(), frozenset({"community"})),
    })

    await bulk.bulk_refresh(datasets="members", skills="all")

    sync.assert_awaited_once_with(["members"], raise_on_error=True)


@pytest.mark.asyncio
async def test_collection_failure_preserves_partial_files_and_does_not_block_other_insights(
    mock_env, monkeypatch, caplog,
):
    locations = {name: dossier(name) for name in ("broken", "healthy")}
    scope(monkeypatch, {name: "community" for name in locations})
    calls = []

    def collect(name):
        profile(locations[name], "jane")
        if name == "broken":
            raise RuntimeError("publication interrupted")

    async def sync(datasets, **kwargs):
        assert get_storage().exists(f"{locations[datasets[0]].raw_rel}/linkedin/jane.json")

    monkeypatch.setattr(acquisition, "LinkedInResolver", lambda name: SimpleNamespace(
        collect_pending_profiles=lambda: collect(name),
    ))
    monkeypatch.setattr(bulk, "sync_datasets", sync)
    monkeypatch.setattr(bulk, "SKILL_REGISTRY", {
        "insight": SkillSpec(lambda name: calls.append(name), frozenset({"community"})),
    })

    with pytest.raises(bulk.BulkRefreshError):
        await bulk.bulk_refresh(datasets="broken,healthy", skills="all")

    assert sorted(calls) == ["broken", "healthy"]
    assert "| broken | linkedin-collection | failed: publication interrupted |" in caplog.text


@pytest.mark.asyncio
async def test_failed_late_ingestion_skips_only_affected_dataset_and_its_dependants(
    mock_env, monkeypatch, caplog,
):
    locations = {name: dossier(name) for name in ("broken", "healthy")}
    scope(monkeypatch, {name: "community" for name in locations})
    collections = Counter()
    profiles = []

    def collect(name):
        collections[name] += 1
        if collections[name] == 2:
            profile(locations[name], "late")

    async def sync(datasets, **kwargs):
        if datasets == ["broken"] and collections["broken"] == 2:
            raise RuntimeError("cannot ingest late profile")

    monkeypatch.setattr(acquisition, "LinkedInResolver", lambda name: SimpleNamespace(
        collect_pending_profiles=lambda: collect(name),
    ))
    monkeypatch.setattr(bulk, "sync_datasets", sync)
    monkeypatch.setattr(bulk, "SKILL_REGISTRY", {
        "persons_in_dataset": SkillSpec(AsyncMock(), frozenset({"community"})),
        "person_profile": SkillSpec(lambda name: profiles.append(name), frozenset({"community"}),
                                    depends_on=("persons_in_dataset",)),
        "consumer": SkillSpec(AsyncMock(), frozenset({"community"}), depends_on=("person_profile",)),
    })

    with pytest.raises(bulk.BulkRefreshError):
        await bulk.bulk_refresh(datasets="broken,healthy", skills="all")

    assert profiles == ["healthy"]
    assert "| broken | linkedin-ingestion | failed: cannot ingest late profile |" in caplog.text
    assert "| broken | person_profile | skipped:" in caplog.text
    assert "| broken | consumer | skipped:" in caplog.text


@pytest.mark.asyncio
async def test_companyresearch_collection_errors_do_not_prevent_linkedin_collection(mock_env, monkeypatch):
    dossier("example", "startups")
    visited = []
    monkeypatch.setattr(acquisition, "collect_companyresearch", AsyncMock(return_value=[
        SimpleNamespace(startup="example", status="error", error="download failed"),
    ]))
    monkeypatch.setattr(acquisition, "LinkedInResolver", lambda name: SimpleNamespace(
        collect_pending_profiles=lambda: visited.append(name),
    ))

    changed, errors = await acquisition.collect_pending_sources(["example"], include_companyresearch=True)

    assert visited == ["example"]
    assert changed == set()
    assert errors == {("example", "companyresearch-collection"): "download failed"}
