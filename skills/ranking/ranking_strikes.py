"""Rank profiles in small groups, where a place in the lower half is a strike."""

import asyncio
import random
from typing import Any, Dict, List, Tuple

from lib.infrastructure.logging import get_logger
from skills.ranking.ranking_top_k import rank_chunk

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


def _deal(active: List[str], strikes: Dict[str, int]) -> List[List[str]]:
    """Deal groups of up to 8 that share out the profiles with a strike evenly."""
    count = -(-len(active) // GROUP_SIZE)
    ordered = sorted(active, key=lambda profile_id: (strikes[profile_id], random.random()))
    groups = [ordered[start::count] for start in range(count)]
    for group in groups:
        random.shuffle(group)
    return groups


async def ranking_strikes(
    objective: str,
    all_profiles: Dict[str, str],
    top_k: int = 16,
) -> Tuple[List[Dict[str, Any]], int]:
    """Find the top profiles; same arguments and result as ``ranking_top_k``.

    The last 8 are ranked together twice, and their average place counts. Those
    who went out last follow them.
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

    # A round can leave fewer than 8; those who went out last fill the group.
    missing = GROUP_SIZE - len(active)
    finalists, reserves = active + went_out[:missing], went_out[missing:]
    places = dict.fromkeys(finalists, 0)
    for _ in range(2):
        random.shuffle(finalists)
        for index, profile_id in enumerate(await rank(finalists)):
            places[profile_id] += index
    ranked_ids = (sorted(finalists, key=places.__getitem__) + reserves)[:top_k]
    results = [
        {"id": profile_id, "text": all_profiles[profile_id], "rank": index + 1}
        for index, profile_id in enumerate(ranked_ids)
    ]
    return results, len(results)
