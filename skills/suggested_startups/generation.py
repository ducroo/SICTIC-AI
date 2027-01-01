"""Startup-profile ranking and report rendering."""

from __future__ import annotations

from dataclasses import dataclass

from lib.insights import InsightFile
from lib.infrastructure.ai_text_generation import json_prompt_over_limit
from lib.infrastructure.errors import InputError
from lib.infrastructure.logging import get_logger
from lib.startups.dealum.manifest import dealum_url_for_startup
from skills.ranking.ranking_rationale import (
    shared_profiles_rationale,
    shared_rationale_request,
)
from skills.ranking.ranking_top_k import rank_shared_profiles, shared_ranking_request

logger = get_logger(__name__)


@dataclass(frozen=True)
class Suggestion:
    startup_name: str
    rank: int
    rationale: str


def compile_startup_profiles(profiles: list[InsightFile]) -> dict[str, str]:
    logger.info(
        "Compiling %d selected startup profiles for evaluation...",
        len(profiles),
    )
    compiled: dict[str, str] = {}
    for profile in profiles:
        if profile.dataset in compiled:
            raise ValueError(
                f"Duplicate startup profile ID {profile.dataset!r}."
            )
        compiled[profile.dataset] = profile.content()
    return compiled


def _shared_objective_and_subject(
    investor: str,
    investor_profile: str,
    objective_template: str,
) -> tuple[str, str]:
    """Split the prompt: everything before the investor is the same for all investors."""
    shared_objective, _, rest = objective_template.partition("{{investor_profile}}")
    subject = f"=== INVESTOR PROFILE: {investor} ===\n{investor_profile}{rest}"
    return shared_objective.strip(), subject.strip()


def require_list_fits(
    investors: list[tuple[str, str]],
    startup_profiles: dict[str, str],
    objective_template: str,
    max_startups: int,
) -> None:
    """Refuse before any model call if a local model cannot take the longest prompt."""
    investor, investor_profile = max(investors, key=lambda item: len(item[0]) + len(item[1]))
    objective, subject = _shared_objective_and_subject(investor, investor_profile, objective_template)
    # The longest IDs give the longest list of chosen startups.
    chosen = sorted(startup_profiles, key=len, reverse=True)[:max_startups]
    ranked_items = [{"id": name, "rank": index + 1} for index, name in enumerate(chosen)]
    requests = (
        shared_ranking_request(objective, subject, startup_profiles),
        shared_rationale_request(ranked_items, objective, subject, startup_profiles),
    )
    excess = [over for request in requests if (over := json_prompt_over_limit(**request))]
    if excess:
        tokens, limit = max(excess)
        raise InputError(
            f"The profiles of {len(startup_profiles)} startups need about {tokens:,} tokens in one "
            f"prompt, but the local model takes at most {limit:,} (OLLAMA_CONTEXT_LENGTH_MAX). "
            "Name fewer startups with --startups, or raise the limit if the model allows it."
        )


async def generate_report(
    investor: str,
    investor_profile: str,
    startup_profiles: dict[str, str],
    objective_template: str,
    max_startups: int,
) -> str:
    shared_objective, subject = _shared_objective_and_subject(
        investor, investor_profile, objective_template,
    )
    logger.info(
        "Ranking %d startups for %s...",
        len(startup_profiles),
        investor,
    )
    ranked_items = await rank_shared_profiles(
        objective=shared_objective,
        subject=subject,
        profiles=startup_profiles,
        top_k=max_startups,
    )
    ranked_items = await shared_profiles_rationale(
        ranked_items=ranked_items,
        objective=shared_objective,
        subject=subject,
        profiles=startup_profiles,
    )
    suggestions = [
        Suggestion(
            startup_name=item["id"],
            rank=item["rank"],
            rationale=item["rationale"],
        )
        for item in ranked_items
    ]
    return render_report(investor, suggestions)


def render_report(investor: str, suggestions: list[Suggestion]) -> str:
    rows = []
    for suggestion in suggestions:
        startup = suggestion.startup_name.replace("|", "\\|")
        dealum_url = dealum_url_for_startup(suggestion.startup_name)
        dealum_link = (
            f"[Open in Dealum]({dealum_url})" if dealum_url else "—"
        )
        rationale = suggestion.rationale.replace("\n", " ").replace(
            "|", "\\|"
        )
        rows.append(f"| {startup} | {dealum_link} | {rationale} |")
    return (
        f"# Startup Suggestions for {investor}\n\n"
        "| Startup | Dealum | Rationale |\n"
        "|---|---|---|\n"
        + "\n".join(rows)
    )
