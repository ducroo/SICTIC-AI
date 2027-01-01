from __future__ import annotations

from collections import Counter

import pytest

import skills.ranking.ranking_top_k as module


def _profiles(count: int) -> dict[str, str]:
    return {f"person-{index:03d}": f"Profile {index}" for index in range(count)}


@pytest.fixture
def judge(monkeypatch):
    """Rank groups by ID and record them; `overrule` may change a ranking."""
    module.random.seed(1)  # the draw decides who meets whom
    groups: list[list[str]] = []

    async def rank_chunk(_objective, profiles):
        groups.append(list(profiles))
        return rank_chunk.overrule(len(groups), sorted(profiles))

    rank_chunk.overrule = lambda _call, ranked: ranked
    monkeypatch.setattr(module, "rank_chunk", rank_chunk)
    rank_chunk.groups = groups
    return rank_chunk


@pytest.mark.asyncio
async def test_finds_the_best_and_reads_each_group_of_at_most_eight(judge):
    profiles = _profiles(444)

    ranked, count = await module.ranking_top_k("Objective", profiles)

    assert count == len(ranked) == 16
    assert [item["rank"] for item in ranked] == list(range(1, 17))
    assert [item["id"] for item in ranked[:5]] == list(profiles)[:5]
    assert ranked[0] == {"id": "person-000", "text": "Profile 0", "rank": 1}
    assert len({item["id"] for item in ranked}) == 16
    assert max(map(len, judge.groups)) == 8
    assert sorted(judge.groups[-1]) == sorted(judge.groups[-2])


@pytest.mark.asyncio
@pytest.mark.parametrize(("count", "strikes_needed"), [(151, 1), (150, 2)])
async def test_one_strike_is_out_only_above_150(judge, count, strikes_needed):
    profiles = _profiles(count)

    await module.ranking_top_k("Objective", profiles)

    # The worst profile is last in every group, so it plays one round per strike.
    played = Counter(profile_id for group in judge.groups for profile_id in group)
    assert played[f"person-{count - 1:03d}"] == strikes_needed


@pytest.mark.asyncio
async def test_a_top_profile_survives_one_wrong_judgement(judge):
    best = "person-000"
    wrong = []

    def overrule(_call, ranked):
        if best in ranked and not wrong:
            wrong.append(ranked)
            return [*(p for p in ranked if p != best), best]
        return ranked

    judge.overrule = overrule

    ranked, _ = await module.ranking_top_k("Objective", _profiles(100))

    assert wrong
    assert ranked[0]["id"] == best


def test_groups_share_out_the_profiles_with_a_strike():
    active = list(_profiles(61))
    strikes = {profile_id: int(index < 20) for index, profile_id in enumerate(active)}

    groups = module._deal(active, strikes)

    assert sorted(p for group in groups for p in group) == active
    assert {len(group) for group in groups} <= {7, 8}
    with_strike = [sum(strikes[p] for p in group) for group in groups]
    assert max(with_strike) - min(with_strike) <= 1


@pytest.mark.asyncio
async def test_final_places_are_averaged_over_two_rankings(judge):
    def overrule(call, ranked):
        # First a, b, c; then c, a, b. The sums of places are a 1, c 2 and b 3.
        return ranked if call == 1 else [ranked[2], ranked[0], ranked[1]]

    judge.overrule = overrule

    ranked, count = await module.ranking_top_k("Objective", dict.fromkeys("abc", "Profile"))

    assert count == 3
    assert [item["id"] for item in ranked] == ["a", "c", "b"]
    assert len(judge.groups) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(("count", "top_k", "expected"), [(0, 16, 0), (1, 16, 1), (9, 16, 9), (40, 3, 3), (40, 40, 40)])
async def test_returns_at_most_the_requested_number(judge, count, top_k, expected):
    ranked, actual = await module.ranking_top_k("Objective", _profiles(count), top_k=top_k)

    assert actual == len({item["id"] for item in ranked}) == expected


@pytest.mark.asyncio
async def test_rejects_a_top_k_below_one():
    with pytest.raises(ValueError, match="top_k"):
        await module.ranking_top_k("Objective", _profiles(3), top_k=0)


@pytest.mark.asyncio
async def test_shared_profiles_average_the_forward_and_reversed_ranking(monkeypatch):
    async def generate_json(_prompt, schema, _reviewer, *, cacheable_prompt_prefix):
        ids = schema["properties"]["ranked_profiles_ids"]["items"]["enum"]
        ranked = ["b", "a", "c", "d"] if ids[0] == "a" else ["b", "c", "d", "a"]
        return {"ranked_profiles_ids": ranked}

    monkeypatch.setattr(module, "generate_json", generate_json)

    ranked = await module.rank_shared_profiles("Objective", "Subject", dict.fromkeys("abcd", "Text"), 3)

    assert [item["id"] for item in ranked] == ["b", "c", "a"]


@pytest.mark.asyncio
async def test_shared_profiles_refuse_a_list_that_is_too_long():
    with pytest.raises(ValueError, match="up to 30"):
        await module.rank_shared_profiles("Objective", "Subject", _profiles(31))
