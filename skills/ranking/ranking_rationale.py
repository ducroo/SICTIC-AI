from functools import partial
from typing import Any, Dict, List

from lib.infrastructure.ai_text_generation import Review, generate_json
from lib.infrastructure.ai_text_generation.json import copy_schema
from lib.infrastructure.configuration import load_repository_config


def _specialize_schema(
    response_schema: dict[str, Any],
    profile_ids: list[str],
    count: int | None = None,
) -> dict[str, Any]:
    specialized = copy_schema(response_schema)
    try:
        results = specialized["properties"]["results"]
        results["minItems"] = len(profile_ids) if count is None else count
        results["maxItems"] = results["minItems"]
        results["items"]["properties"]["id"]["enum"] = profile_ids
    except (KeyError, TypeError) as error:
        raise ValueError(
            "ranking_rationale.response_schema must define "
            "properties.results.items.properties.id."
        ) from error
    return specialized


def _review_rationales(
    output: dict | list,
    *,
    expected_ids: list[str],
) -> Review[dict | list]:
    returned_ids = [result["id"] for result in output["results"]]
    problems = []
    if len(set(returned_ids)) != len(returned_ids):
        problems.append("Duplicate rationale IDs.")
    missing = [item for item in expected_ids if item not in returned_ids]
    if missing:
        problems.append("Missing rationale IDs: " + ", ".join(missing))
    return Review(output, tuple(problems))


async def ranking_rationale(
    ranked_items: List[Dict[str, Any]],
    objective: str,
) -> List[Dict[str, Any]]:
    """Add concise rationales while preserving canonical profile identity."""
    if not ranked_items:
        return []

    section = load_repository_config("ranking_rationale")
    profile_ids = [item["id"] for item in ranked_items]
    response_schema = _specialize_schema(
        section["response_schema"],
        profile_ids,
    )
    profiles_text = "\n\n---\n\n".join(
        f"### Rank {item['rank']} | Profile ID: {item['id']}\n\n"
        f"{item.get('text', 'Content missing.')}"
        for item in ranked_items
    )
    prompt = (
        section["rationale_instructions"]
        .replace("{{objective}}", objective)
        .replace("{{profiles_text}}", profiles_text)
    )
    response = await generate_json(
        prompt,
        response_schema,
        partial(_review_rationales, expected_ids=profile_ids),
    )
    return _add_rationales(ranked_items, response)


async def shared_profiles_rationale(
    ranked_items: List[Dict[str, Any]],
    objective: str,
    subject: str,
    profiles: Dict[str, str],
) -> List[Dict[str, Any]]:
    """Add rationales after `rank_shared_profiles`, with the same shared list first.

    The list, its order and the response schema are the same for every subject. Only
    the end names the subject and the ranked profiles.
    """
    if not ranked_items:
        return []

    response = await generate_json(
        reviewer=partial(_review_rationales, expected_ids=[item["id"] for item in ranked_items]),
        **shared_rationale_request(ranked_items, objective, subject, profiles),
    )
    return _add_rationales(ranked_items, response)


def shared_rationale_request(
    ranked_items: List[Dict[str, Any]],
    objective: str,
    subject: str,
    profiles: Dict[str, str],
) -> dict[str, Any]:
    """Return the arguments of the model request that explains a shared ranking."""
    section = load_repository_config("ranking_rationale")
    profiles_text = "\n\n---\n\n".join(
        f"### Profile ID: {profile_id}\n\n{text}"
        for profile_id, text in profiles.items()
    )
    ranking = "\n".join(f"{item['rank']}. {item['id']}" for item in ranked_items)
    return {
        "prompt": (
            f"{subject}\n\n## Final ranking\n\n{ranking}\n\n"
            "Write one rationale for each profile in this final ranking, and none for the others."
        ),
        "schema": _specialize_schema(
            section["response_schema"],
            list(profiles),
            len(ranked_items),
        ),
        "cacheable_prompt_prefix": (
            section["rationale_instructions"]
            .replace("{{objective}}", objective)
            .replace("{{profiles_text}}", profiles_text)
        ),
    }


def _add_rationales(
    ranked_items: List[Dict[str, Any]],
    response: dict | list,
) -> List[Dict[str, Any]]:
    rationale_lookup = {
        result["id"]: result["rationale"].strip()
        for result in response["results"]
    }

    for item in ranked_items:
        item["rationale"] = rationale_lookup[item["id"]]
    return ranked_items
