from __future__ import annotations

from types import SimpleNamespace

import pytest

from skills.ranking import ranking_rationale, ranking_top_k
from skills.suggested_startups import generation


def test_compile_startup_profiles_returns_id_to_content_mapping():
    profiles = [
        SimpleNamespace(dataset="alpha", content=lambda: "Alpha profile"),
        SimpleNamespace(dataset="beta", content=lambda: "Beta profile"),
    ]

    assert generation.compile_startup_profiles(profiles) == {
        "alpha": "Alpha profile",
        "beta": "Beta profile",
    }


def test_compile_startup_profiles_rejects_duplicate_ids():
    profiles = [
        SimpleNamespace(dataset="alpha", content=lambda: "First"),
        SimpleNamespace(dataset="alpha", content=lambda: "Second"),
    ]

    with pytest.raises(ValueError, match="Duplicate startup profile ID"):
        generation.compile_startup_profiles(profiles)


@pytest.mark.asyncio
async def test_generate_report_propagates_ranking_failure(monkeypatch):
    async def failing_ranking(**_kwargs):
        raise ValueError("invalid chunk ranking")

    monkeypatch.setattr(generation, "rank_shared_profiles", failing_ranking)

    with pytest.raises(ValueError, match="invalid chunk ranking"):
        await generation.generate_report(
            "Jane Doe",
            "Investor profile",
            {"alpha": "Alpha profile"},
            "Assess fit for {{investor_profile}}",
            1,
        )


@pytest.mark.asyncio
async def test_investors_share_everything_but_their_own_profile(monkeypatch):
    calls = []

    async def fake_generate_json(prompt, schema, reviewer, *, cacheable_prompt_prefix):
        calls.append((cacheable_prompt_prefix, schema, prompt))
        if "results" in schema["properties"]:
            chosen = ["beta", "alpha"]
            output = {"results": [{"id": name, "rationale": f"About {name}."} for name in chosen]}
        else:
            output = {"ranked_profiles_ids": ["beta", "alpha", "gamma"]}
        review = reviewer(output)
        assert not review.problems
        return review.output

    monkeypatch.setattr(ranking_top_k, "generate_json", fake_generate_json)
    monkeypatch.setattr(ranking_rationale, "generate_json", fake_generate_json)
    monkeypatch.setattr(generation, "dealum_url_for_startup", {"alpha": "https://dealum.test/alpha"}.get)
    startups = {"alpha": "Alpha profile", "beta": "Beta profile", "gamma": "Gamma profile"}

    async def report(investor):
        calls.clear()
        text = await generation.generate_report(
            investor, f"Profile of {investor}", startups, "Assess fit.\n\n{{investor_profile}}", 2,
        )
        return text, list(calls)

    text, first = await report("Jane Doe")
    _, second = await report("John Roe")

    assert text.index("About beta.") < text.index("About alpha.")
    assert "| alpha | [Open in Dealum](https://dealum.test/alpha) | About alpha. |" in text
    assert "| beta | — | About beta. |" in text
    assert "gamma" not in text
    assert len(first) == 3
    assert [call[:2] for call in first] == [call[:2] for call in second]
    for prefix, _schema, prompt in first:
        assert all(profile in prefix for profile in startups.values())
        assert "Jane Doe" not in prefix
        assert "Profile of Jane Doe" in prompt
    forward, reverse = first[0][0], first[1][0]
    assert forward.index("Alpha profile") < forward.index("Gamma profile")
    assert reverse.index("Gamma profile") < reverse.index("Alpha profile")
