from typing import List, Optional

from lib.model_config import llm_model
from lib.infrastructure.logging import get_logger
from lib.slugify import slugify
from lib.insights import InsightFile, InsightResult
from lib.infrastructure.configuration import (
    config_cache_key,
    load_repository_config,
)
from skills.startup_profile.startup_profile import startup_profile
from skills.ranking.ranking_persons import load_person_profiles, ranking_persons
from skills.ranking.ranking_strikes import ranking_strikes

logger = get_logger(__name__)

async def expert_search(startup: str, include: Optional[List[str]] = None, exclude: Optional[List[str]] = None, top_k: int = 16, *, force_refresh: bool = False) -> InsightResult:
    """
    Rank stored person profiles for a startup's due-diligence expertise needs.
    """
    startup_slug = slugify(startup)
    from lib.startups.sources import ensure_startup_dataset

    status = await ensure_startup_dataset(startup_slug)
    startup_slug = status.dataset_slug
    startup = startup_slug
    default_llm = llm_model()
    
    try:
        config = load_repository_config()
        objective_template = config['expert_search']['objective']
    except Exception as e:
        logger.error(f"[{startup_slug}] Failed to load configuration: {e}")
        raise RuntimeError(f"Failed to load configuration: {e}") from e
    insight = InsightFile(
        dataset=startup_slug,
        skill="expert_search",
        model=default_llm,
        source_datasets=[startup_slug, "sictic-members"],
        config_key=config_cache_key(
            config["expert_search"],
            config.get("ranking_top_k", {}),
            config.get("ranking_rationale", {}),
            config.get("structured_output", {}),
            {
                "target_experts": include,
                "exclude_experts": exclude,
                "top_k": top_k,
            },
        ),
    )
    stored = insight.find(selection="any")
    if stored is not None and stored.model == "manual":
        return [stored]
    # 1. Fetch Startup Profile
    logger.info(f"[{startup_slug}] Fetching startup profile...")
    try:
        [profile_insight] = await startup_profile(startup)
        profile_content = profile_insight.content()
    except Exception as e:
        logger.error(f"[{startup_slug}] Failed to generate/fetch startup profile: {e}")
        raise RuntimeError(f"Failed to generate/fetch startup profile: {e}") from e

    # Indexed dataset revisions do not track edits to profile insights.
    selection = {
        "source_dossiers": ["sictic-members"],
        "skill": "person_profile",
        "candidates": include,
        "optout": exclude,
    }
    _, person_profiles = load_person_profiles(**selection)
    insight.config_key = config_cache_key(
        insight.config_key,
        {"startup_profile": profile_content, "person_profiles": person_profiles},
    )
    if reusable := insight.find(selection="manual" if force_refresh else "reusable"):
        return [reusable]

    objective = objective_template.replace("{{startup_profile}}", profile_content)

    # 3. Call ranking_persons Engine
    logger.info(f"[{startup_slug}] Invoking ranking_persons engine for expert search...")
    
    result = await ranking_persons(
        **selection,
        objective=objective,
        top_k=top_k,
        engine=ranking_strikes,
    )
    
    # 4. Output & Persistence
    insight.save(result)
    logger.info(f"[{startup_slug}] Expert search complete. Results saved to {insight.path}")

    return [insight]
