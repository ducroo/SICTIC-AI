import asyncio
import random
from dataclasses import dataclass
from functools import partial
from typing import Any, Dict, List, Tuple

from lib.infrastructure.ai_text_generation import Review, generate_json
from lib.infrastructure.ai_text_generation.json import copy_schema
from lib.infrastructure.logging import get_logger
from lib.infrastructure.configuration import load_repository_config

logger = get_logger(__name__)

GROUP_SIZE = 8

# While more than this many profiles are left, one strike is out; after that, two.
# Early groups hold many weak profiles, so a strong one rarely lands in the lower
# half. Near the end every group is strong, and a single wrong judgement would drop
# a top profile. Each one-strike round halves the field (444, 222, 111), so 150
# gives two such rounds for about 444 members.
#
# Chosen on 1 January 2027. Simulated with 444 profiles and random judging errors
# about as large as those of the model we use (gpt-6-luna):
#
#   rule                    a true top 5 is missing from the 16   profiles read
#   one strike above 150                2.4%                         1,126
#   one strike above 100                3.2%                         1,007
#   always two strikes                  2.5%                         1,806
#   always one strike                   7.8%                           896
#
# Revisit it when the model, the prompt or the number of members changes a lot.
ONE_STRIKE_ABOVE = 150

# `rank_shared_profiles` ranks up to this many profiles in one call. Tested with 20.
# SICTIC suggests startups about once a quarter, for about 24 deep dives. Test a
# longer list before raising the limit.
SHARED_PROFILES_LIMIT = 30


@dataclass(frozen=True)
class RankingInspection:
    ranked_ids: list[str]
    duplicates: list[str]
    missing: list[str]
    repaired_ids: list[str]

    @property
    def valid(self) -> bool:
        return not self.duplicates and not self.missing


def _specialize_schema(
    response_schema: dict[str, Any],
    profile_ids: list[str],
) -> dict[str, Any]:
    specialized = copy_schema(response_schema)
    try:
        ranked_ids = specialized["properties"]["ranked_profiles_ids"]
        ranked_ids["items"]["enum"] = profile_ids
        ranked_ids["minItems"] = len(profile_ids)
        ranked_ids["maxItems"] = len(profile_ids)
    except (KeyError, TypeError) as error:
        raise ValueError(
            "ranking_top_k.response_schema must define "
            "properties.ranked_profiles_ids.items."
        ) from error
    return specialized


def _inspect_ranked_ids(
    ranked_ids: list[str],
    expected_ids: list[str],
) -> RankingInspection:
    seen: set[str] = set()
    duplicates: list[str] = []
    repaired: list[str] = []
    for profile_id in ranked_ids:
        if profile_id in seen:
            if profile_id not in duplicates:
                duplicates.append(profile_id)
            continue
        seen.add(profile_id)
        repaired.append(profile_id)
    missing = [profile_id for profile_id in expected_ids if profile_id not in seen]
    repaired.extend(missing)
    return RankingInspection(
        ranked_ids=list(ranked_ids),
        duplicates=duplicates,
        missing=missing,
        repaired_ids=repaired,
    )


def _review_ranking(
    output: dict | list,
    *,
    expected_ids: list[str],
) -> Review[dict | list]:
    inspection = _inspect_ranked_ids(output["ranked_profiles_ids"], expected_ids)
    if inspection.valid:
        return Review(output)
    logger.warning(
        "Corrected duplicate ranking IDs; duplicates=%s, restored=%s",
        inspection.duplicates,
        inspection.missing,
    )
    return Review({"ranked_profiles_ids": inspection.repaired_ids})


async def rank_chunk(objective: str, profiles: Dict[str, str]) -> List[str]:
    """Rank a small set of profiles and return all IDs best to worst."""
    profile_ids = list(profiles.keys())
    if len(profile_ids) <= 1:
        return profile_ids

    section = load_repository_config("ranking_top_k")
    response_schema = _specialize_schema(
        section["response_schema"],
        profile_ids,
    )
    prefix = _ranking_prompt_prefix(
        section["ranking_instructions"],
        objective,
    )
    prompt = _ranking_batch_prompt(profiles)
    response = await generate_json(
        prompt,
        response_schema,
        partial(_review_ranking, expected_ids=profile_ids),
        cacheable_prompt_prefix=prefix,
    )
    return response["ranked_profiles_ids"]


def _ranking_prompt_prefix(instructions: str, objective: str) -> str:
    """Render the stable objective and instructions shared by every chunk."""
    if instructions.count("{{objective}}") != 1:
        raise ValueError(
            "ranking_top_k.ranking_instructions must contain "
            "{{objective}} exactly once."
        )
    return instructions.replace("{{objective}}", objective).strip()


def _ranking_batch_prompt(profiles: Dict[str, str]) -> str:
    """Render the profiles and identifiers that vary for each chunk."""
    profile_ids = list(profiles)
    profiles_text = "\n\n".join(
        f"ID: {profile_id}\n{profiles[profile_id]}"
        for profile_id in profile_ids
    )
    return (
        "## Profiles to rank\n\n"
        f"{profiles_text}\n\n"
        "## Current batch\n\n"
        f"Number of profiles: {len(profile_ids)}\n"
        f"Profile IDs: {', '.join(profile_ids)}\n\n"
        "Return every supplied profile ID exactly once, ordered from best "
        "to worst. Do not repeat, omit, or introduce profile IDs."
    )


def _deal(active: List[str], strikes: Dict[str, int]) -> List[List[str]]:
    """Deal groups of up to 8 that share out the profiles with a strike evenly."""
    count = -(-len(active) // GROUP_SIZE)
    ordered = sorted(active, key=lambda profile_id: (strikes[profile_id], random.random()))
    groups = [ordered[start::count] for start in range(count)]
    for group in groups:
        random.shuffle(group)
    return groups


async def ranking_top_k(
    objective: str,
    all_profiles: Dict[str, str],
    top_k: int = 16,
) -> Tuple[List[Dict[str, Any]], int]:
    """Find the top profiles in groups of 8, where the lower half gets a strike.

    The last 8 are ranked together twice, and their average place counts. Those
    that went out last follow them.
    """
    if top_k < 1:
        raise ValueError("top_k must be at least 1.")

    async def rank(group: List[str]) -> List[str]:
        return await rank_chunk(objective, {profile_id: all_profiles[profile_id] for profile_id in group})

    active = list(all_profiles)
    strikes = dict.fromkeys(active, 0)
    went_out: List[str] = []  # the latest first
    while len(active) > GROUP_SIZE:
        strikes_allowed = 1 if len(active) > ONE_STRIKE_ABOVE else 2
        logger.info("Ranking %d profiles; out after %d strike(s).", len(active), strikes_allowed)
        rankings = await asyncio.gather(*(rank(group) for group in _deal(active, strikes)))
        place_in_group: Dict[str, float] = {}
        for ranked in rankings:
            for index, profile_id in enumerate(ranked):
                place_in_group[profile_id] = index / len(ranked)
            # The middle of an odd group gets no strike.
            for profile_id in ranked[len(ranked) - len(ranked) // 2:]:
                strikes[profile_id] += 1
        out = [profile_id for profile_id in active if strikes[profile_id] >= strikes_allowed]
        went_out = sorted(out, key=place_in_group.__getitem__) + went_out
        active = [profile_id for profile_id in active if strikes[profile_id] < strikes_allowed]

    # A round can leave fewer than 8; those that went out last fill the group.
    missing = GROUP_SIZE - len(active)
    finalists, reserves = active + went_out[:missing], went_out[missing:]
    places = dict.fromkeys(finalists, 0)
    for _ in range(2):
        random.shuffle(finalists)
        for index, profile_id in enumerate(await rank(finalists)):
            places[profile_id] += index
    ranked_ids = (sorted(finalists, key=places.__getitem__) + reserves)[:top_k]
    results = _ranked_items(ranked_ids, all_profiles)
    return results, len(results)


def _ranked_items(ranked_ids: List[str], profiles: Dict[str, str]) -> List[Dict[str, Any]]:
    return [
        {"id": profile_id, "text": profiles[profile_id], "rank": index + 1}
        for index, profile_id in enumerate(ranked_ids)
    ]


async def rank_shared_profiles(
    objective: str,
    subject: str,
    profiles: Dict[str, str],
    top_k: int = 16,
) -> List[Dict[str, Any]]:
    """Rank one short list for one of many subjects, such as startups for an investor.

    The profiles and the objective come first and the subject last, so the provider
    can reuse everything before the subject. This needs the same text and the same
    order of IDs for every subject: the list is ranked once forward and once
    reversed instead of shuffled, and the average place counts.
    """
    if top_k < 1:
        raise ValueError("top_k must be at least 1.")
    if len(profiles) > SHARED_PROFILES_LIMIT:
        raise ValueError(f"Only up to {SHARED_PROFILES_LIMIT} profiles can share one list.")
    if len(profiles) <= 1:
        return _ranked_items(list(profiles), profiles)

    async def rank(profile_ids: List[str]) -> List[str]:
        ordered = {profile_id: profiles[profile_id] for profile_id in profile_ids}
        response = await generate_json(
            reviewer=partial(_review_ranking, expected_ids=profile_ids),
            **shared_ranking_request(objective, subject, ordered),
        )
        return response["ranked_profiles_ids"]

    forward = list(profiles)
    rankings = await asyncio.gather(rank(forward), rank(forward[::-1]))
    places = {profile_id: sum(ranked.index(profile_id) for ranked in rankings) for profile_id in forward}
    return _ranked_items(sorted(forward, key=places.__getitem__)[:top_k], profiles)


def shared_ranking_request(
    objective: str,
    subject: str,
    profiles: Dict[str, str],
) -> dict[str, Any]:
    """Return the arguments of the model request that ranks a shared list."""
    section = load_repository_config("ranking_top_k")
    instructions = _ranking_prompt_prefix(section["ranking_instructions"], objective)
    return {
        "prompt": subject,
        "schema": _specialize_schema(section["response_schema"], list(profiles)),
        "cacheable_prompt_prefix": f"{_ranking_batch_prompt(profiles)}\n\n{instructions}",
    }
