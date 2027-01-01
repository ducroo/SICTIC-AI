import pytest
from importlib import import_module

from lib.storage import get_storage
from lib.datasets.paths import dataset_location_for_domain
from skills.ranking.ranking_strikes import ranking_strikes

advocates_module = import_module("skills.advocates.advocates")
expert_search_module = import_module("skills.expert_search.expert_search")
potential_investors_module = import_module(
    "skills.potential_investors.potential_investors"
)


async def _fake_startup_profile(*args, **kwargs):
    class FakeStartupProfileInsight:
        def content(self):
            return "Startup profile"

    return [FakeStartupProfileInsight()]


async def _fake_ranking_persons(*args, **kwargs):
    return "Ranked result"


def _create_route_datasets(module):
    if module is advocates_module:
        location = dataset_location_for_domain("sictic-members", "community")
    else:
        location = dataset_location_for_domain("example-startup", "startups")
    get_storage().mkdir(location.raw_rel)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "module,func_name,config_key,args",
    [
        (
            expert_search_module,
            "expert_search",
            "expert_search",
            ("example-startup",),
        ),
        (
            potential_investors_module,
            "potential_investors",
            "potential_investors",
            ("example-startup",),
        ),
        (
            advocates_module,
            "advocates",
            "advocates",
            ("example-event", "Event description"),
        ),
    ],
)
async def test_ranking_skill_uses_person_profile_insights(
    mock_env,
    mocker,
    module,
    func_name,
    config_key,
    args,
):
    _create_route_datasets(module)
    mocker.patch.object(module.InsightFile, "save")
    if hasattr(module, "startup_profile"):
        mocker.patch.object(module, "load_person_profiles", return_value=({}, {}))
        mocker.patch.object(
            module,
            "startup_profile",
            side_effect=_fake_startup_profile,
        )
    mocker.patch.object(
        module,
        "load_repository_config",
        return_value={
            config_key: {
                "objective": "Objective {{startup_profile}}{{overview_event}}"
            },
            "ranking_top_k": {"ranking_instructions": "ranking-v1"},
            "ranking_rationale": {
                "rationale_instructions": "rationale-v1"
            },
            "structured_output": {"json_response_instructions": "json-v1"},
        },
    )
    ranking = mocker.patch.object(
        module,
        "ranking_persons",
        side_effect=_fake_ranking_persons,
    )

    result = await getattr(module, func_name)(*args)

    assert len(result) == 1
    assert result[0].skill == func_name
    assert ranking.await_args.kwargs["source_dossiers"] == ["sictic-members"]
    assert ranking.await_args.kwargs["skill"] == "person_profile"
    engine = ranking_strikes if module is expert_search_module else None
    assert ranking.await_args.kwargs.get("engine") is engine
    assert "ranking-v1" in result[0].config_key
    assert "rationale-v1" in result[0].config_key
    assert "json-v1" in result[0].config_key


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "module,func_name,args",
    [
        (
            expert_search_module,
            "expert_search",
            ("example-startup",),
        ),
        (
            potential_investors_module,
            "potential_investors",
            ("example-startup",),
        ),
        (
            advocates_module,
            "advocates",
            ("example-event", "Event description"),
        ),
    ],
)
async def test_ranking_skills_pass_person_references_without_slugifying(
    mock_env,
    mocker,
    module,
    func_name,
    args,
):
    _create_route_datasets(module)
    mocker.patch.object(module.InsightFile, "save")
    if hasattr(module, "startup_profile"):
        mocker.patch.object(module, "load_person_profiles", return_value=({}, {}))
        mocker.patch.object(module, "startup_profile", side_effect=_fake_startup_profile)
    config_key = func_name
    mocker.patch.object(
        module,
        "load_repository_config",
        return_value={
            config_key: {
                "objective": "Objective {{startup_profile}}{{overview_event}}"
            }
        },
    )
    ranking = mocker.patch.object(
        module,
        "ranking_persons",
        side_effect=_fake_ranking_persons,
    )

    await getattr(module, func_name)(
        *args, include=["Uli Muster"], exclude=["jane@sictic.ch"],
    )

    assert ranking.await_args.kwargs["candidates"] == ["Uli Muster"]
    assert ranking.await_args.kwargs["optout"] == ["jane@sictic.ch"]
