import asyncio
from types import SimpleNamespace

import pytest

from lib.datasets.paths import dataset_location_for_domain
from lib.storage import get_storage
from skills.bulk_refresh import bulk_refresh as bulk_refresh_module
from skills.skill_registry import SkillSpec, expand_skill_dependencies


def test_registry_uses_canonical_python_skill_names():
    for name, spec in bulk_refresh_module.SKILL_REGISTRY.items():
        if spec.func is not None:
            assert name == spec.load().__name__
        assert "-" not in name
        assert all(dependency in bulk_refresh_module.SKILL_REGISTRY for dependency in (*spec.depends_on, *spec.depends_on_community))


def test_person_profile_dependency_includes_persons_in_dataset():
    assert expand_skill_dependencies(["person_profile"]) == [
        "persons_in_dataset",
        "person_profile",
    ]


def test_nested_dependencies_are_expanded_in_registry_order():
    assert expand_skill_dependencies(["team_profile"]) == [
        "startup_profile",
        "startup_sector",
        "persons_in_dataset",
        "person_profile",
        "team_profile",
    ]


def test_default_dataset_scope_is_active_source_domains(mocker):
    locations = {
        "active-startup": SimpleNamespace(domain="startups"),
        "inactive-member": SimpleNamespace(domain="community"),
    }
    list_names = mocker.patch.object(
        bulk_refresh_module,
        "list_all_dataset_names",
        return_value=list(locations),
    )
    mocker.patch.object(
        bulk_refresh_module,
        "dataset_location",
        side_effect=lambda name: locations[name],
    )
    mocker.patch.object(
        bulk_refresh_module,
        "is_active_dataset",
        side_effect=lambda name: name == "active-startup",
    )

    scope = bulk_refresh_module._select_datasets(None)

    assert scope.names == ("active-startup",)
    list_names.assert_called_once_with(domains=("startups", "community"))


def test_all_dataset_scope_includes_inactive_source_datasets(mocker):
    locations = {
        "active-startup": SimpleNamespace(domain="startups"),
        "inactive-member": SimpleNamespace(domain="community"),
    }
    mocker.patch.object(
        bulk_refresh_module,
        "list_all_dataset_names",
        return_value=list(locations),
    )
    mocker.patch.object(
        bulk_refresh_module,
        "dataset_location",
        side_effect=lambda name: locations[name],
    )

    scope = bulk_refresh_module._select_datasets("all")

    assert scope.names == ("active-startup", "inactive-member")


def test_explicit_generated_dataset_is_rejected(mock_env):
    location = dataset_location_for_domain("person_profile", "generated")
    get_storage().mkdir(location.raw_rel)

    with pytest.raises(ValueError, match="unsupported bulk_refresh domain"):
        bulk_refresh_module._select_datasets("person_profile")


@pytest.mark.parametrize("selector,excluded,expected", [
    (None, "sictic-members", ("active-startup", "inactive-startup")),
    ("all", "sictic-members", ("active-startup", "inactive-startup")),
    ("active-startup,inactive-startup", "inactive-startup", ("active-startup",)),
    ("active-startup", "sictic-members", ("active-startup",)),
    ("active-startup", "active-startup", ()),
    (None, " SICTIC Members , inactive-startup,sictic-members ", ("active-startup",)),
])
def test_exclusions_subtract_from_all_or_explicit_scope(mocker, selector, excluded, expected):
    locations = {name: SimpleNamespace(domain=domain) for name, domain in [
        ("active-startup", "startups"), ("inactive-startup", "startups"), ("sictic-members", "community")
    ]}
    mocker.patch.object(bulk_refresh_module, "list_all_dataset_names", return_value=list(locations))
    mocker.patch.object(bulk_refresh_module, "dataset_location", side_effect=locations.__getitem__)
    active = mocker.patch.object(bulk_refresh_module, "is_active_dataset", return_value=False)
    scope = bulk_refresh_module._select_datasets(selector, excluded)
    assert scope.names == expected
    assert set(scope.domains) == set(expected)
    active.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("excluded", ["typo", "known,typo", " , "])
async def test_invalid_exclusions_fail_before_preparation(mocker, excluded):
    mocker.patch.object(bulk_refresh_module, "list_all_dataset_names", return_value=["known"])
    prepare = mocker.patch.object(bulk_refresh_module, "_prepare_datasets")
    with pytest.raises(ValueError, match="Unknown excluded source datasets|exclude must contain"):
        await bulk_refresh_module.bulk_refresh(exclude=excluded)
    prepare.assert_not_called()


@pytest.mark.asyncio
async def test_excluding_every_dataset_skips_preparation(mocker):
    mocker.patch.object(bulk_refresh_module, "list_all_dataset_names", return_value=["known"])
    mocker.patch.object(bulk_refresh_module, "dataset_location", return_value=SimpleNamespace(domain="startups"))
    prepare = mocker.patch.object(bulk_refresh_module, "_prepare_datasets")
    await bulk_refresh_module.bulk_refresh(exclude="known", skills="persons_in_dataset")
    prepare.assert_not_called()


@pytest.mark.asyncio
async def test_dependencies_run_before_dependants(mock_env, mocker):
    calls = []

    async def fake_sync(datasets, raise_on_error=False):
        calls.append(("sync", tuple(datasets), raise_on_error))

    async def fake_persons(dataset):
        calls.append(("persons_in_dataset", dataset))

    async def fake_profile(dataset):
        calls.append(("person_profile", dataset))

    location = dataset_location_for_domain("sictic-members", "community")
    get_storage().mkdir(location.raw_rel)
    mocker.patch.object(bulk_refresh_module, "sync_datasets", fake_sync)
    mocker.patch.dict(
        bulk_refresh_module.SKILL_REGISTRY,
        {
            "persons_in_dataset": SkillSpec(
                fake_persons,
                frozenset({"community"}),
            ),
            "person_profile": SkillSpec(
                fake_profile,
                frozenset({"community"}),
                depends_on=("persons_in_dataset",),
            ),
        },
        clear=True,
    )

    await bulk_refresh_module.bulk_refresh(
        dossiers="sictic-members",
        skills="person_profile",
    )

    assert calls == [
        ("sync", ("sictic-members",), True),
        ("persons_in_dataset", "sictic-members"),
        ("person_profile", "sictic-members"),
    ]


@pytest.mark.asyncio
async def test_failure_continues_and_transitively_skips_dependants(
    mock_env,
    mocker,
    caplog,
):
    calls = []

    async def fake_sync(datasets, raise_on_error=False):
        return []

    async def fail_root(dataset):
        calls.append(("root", dataset))
        raise ValueError("root exploded")

    async def dependent(dataset):
        calls.append(("dependent", dataset))

    async def transitive(dataset):
        calls.append(("transitive", dataset))

    async def unrelated(dataset):
        calls.append(("unrelated", dataset))

    location = dataset_location_for_domain("members", "community")
    get_storage().mkdir(location.raw_rel)
    mocker.patch.object(bulk_refresh_module, "sync_datasets", fake_sync)
    mocker.patch.dict(
        bulk_refresh_module.SKILL_REGISTRY,
        {
            "root": SkillSpec(fail_root, frozenset({"community"})),
            "dependent": SkillSpec(
                dependent,
                frozenset({"community"}),
                depends_on=("root",),
            ),
            "transitive": SkillSpec(
                transitive,
                frozenset({"community"}),
                depends_on=("dependent",),
            ),
            "unrelated": SkillSpec(unrelated, frozenset({"community"})),
        },
        clear=True,
    )

    with pytest.raises(bulk_refresh_module.BulkRefreshError):
        await bulk_refresh_module.bulk_refresh(
            dossiers="members",
            skills="root,unrelated",
        )

    assert sorted(calls) == [("root", "members"), ("unrelated", "members")]
    assert "| members | dependent | skipped: root failed for members |" in caplog.text
    assert "| members | root | failed: root exploded |" in caplog.text
    assert "| members | transitive | skipped: root failed for members |" in caplog.text


@pytest.mark.asyncio
async def test_cross_domain_failure_skips_all_consumers(mock_env, mocker):
    mocker.patch("skills.bulk_refresh.datasets.DealumAdapter.is_configured", return_value=True)
    mocker.patch("skills.bulk_refresh.datasets.DealumAdapter.list_applications", return_value=[])
    calls = []

    async def fake_sync(datasets, raise_on_error=False):
        return []

    async def fail_profile(dataset):
        calls.append(("person_profile", dataset))
        raise RuntimeError("profile failed")

    async def expert(dataset):
        calls.append(("expert_search", dataset))

    for name, domain in (
        ("members", "community"),
        ("alpha", "startups"),
        ("beta", "startups"),
    ):
        get_storage().mkdir(dataset_location_for_domain(name, domain).raw_rel)
    mocker.patch.object(bulk_refresh_module, "sync_datasets", fake_sync)
    mocker.patch(
        "lib.startups.sources.ensure_startup_dataset",
        side_effect=lambda name, **_: SimpleNamespace(dataset_slug=name),
    )
    mocker.patch.dict(
        bulk_refresh_module.SKILL_REGISTRY,
        {
            "person_profile": SkillSpec(
                fail_profile,
                frozenset({"startups", "community"}),
            ),
            "expert_search": SkillSpec(
                expert,
                frozenset({"startups"}),
                depends_on_community=("person_profile",),
            ),
        },
        clear=True,
    )

    with pytest.raises(bulk_refresh_module.BulkRefreshError):
        await bulk_refresh_module.bulk_refresh(
            dossiers="members,alpha,beta",
            skills="expert_search",
        )

    # The startups' own person profiles are not needed.
    assert calls == [("person_profile", "members")]


@pytest.mark.asyncio
async def test_strict_scope_uses_cached_cross_domain_dependency(mock_env, mocker):
    mocker.patch("skills.bulk_refresh.datasets.DealumAdapter.is_configured", return_value=True)
    mocker.patch("skills.bulk_refresh.datasets.DealumAdapter.list_applications", return_value=[])
    calls = []

    async def fake_sync(datasets, raise_on_error=False):
        return []

    async def profile(dataset):
        calls.append(("person_profile", dataset))

    async def expert(dataset):
        calls.append(("expert_search", dataset))

    get_storage().mkdir(dataset_location_for_domain("alpha", "startups").raw_rel)
    mocker.patch.object(bulk_refresh_module, "sync_datasets", fake_sync)
    mocker.patch(
        "lib.startups.sources.ensure_startup_dataset",
        return_value=SimpleNamespace(dataset_slug="alpha"),
    )
    mocker.patch.dict(
        bulk_refresh_module.SKILL_REGISTRY,
        {
            "person_profile": SkillSpec(
                profile,
                frozenset({"startups", "community"}),
            ),
            "expert_search": SkillSpec(
                expert,
                frozenset({"startups"}),
                depends_on_community=("person_profile",),
            ),
        },
        clear=True,
    )

    await bulk_refresh_module.bulk_refresh(
        dossiers="alpha",
        skills="expert_search",
    )

    assert calls == [("expert_search", "alpha")]


@pytest.mark.asyncio
async def test_ingestion_failure_isolated_to_its_dataset(mock_env, mocker, caplog):
    calls = []

    async def fake_sync(datasets, raise_on_error=False):
        if datasets == ["broken"]:
            raise RuntimeError("cannot ingest")

    async def skill(dataset):
        calls.append(dataset)

    for name in ("broken", "healthy"):
        get_storage().mkdir(
            dataset_location_for_domain(name, "community").raw_rel
        )
    mocker.patch.object(bulk_refresh_module, "sync_datasets", fake_sync)
    mocker.patch.dict(
        bulk_refresh_module.SKILL_REGISTRY,
        {"profile": SkillSpec(skill, frozenset({"community"}))},
        clear=True,
    )

    with pytest.raises(bulk_refresh_module.BulkRefreshError):
        await bulk_refresh_module.bulk_refresh(
            dossiers="broken,healthy",
            skills="profile",
        )

    assert calls == ["healthy"]
    assert "| broken | pre-ingestion | failed: cannot ingest |" in caplog.text
    assert "| broken | profile | skipped: pre-ingestion failed for broken |" in caplog.text


@pytest.mark.asyncio
async def test_independent_jobs_run_concurrently(mock_env, mocker):
    active = 0
    maximum_active = 0

    async def fake_sync(datasets, raise_on_error=False):
        return []

    async def skill(dataset):
        nonlocal active, maximum_active
        active += 1
        maximum_active = max(maximum_active, active)
        await asyncio.sleep(0.01)
        active -= 1

    get_storage().mkdir(
        dataset_location_for_domain("members", "community").raw_rel
    )
    mocker.patch.object(bulk_refresh_module, "sync_datasets", fake_sync)
    mocker.patch.dict(
        bulk_refresh_module.SKILL_REGISTRY,
        {
            "one": SkillSpec(skill, frozenset({"community"})),
            "two": SkillSpec(skill, frozenset({"community"})),
        },
        clear=True,
    )

    await bulk_refresh_module.bulk_refresh(dossiers="members", skills="all")

    assert maximum_active == 2
