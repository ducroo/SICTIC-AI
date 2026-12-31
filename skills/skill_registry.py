from lib.startups.dealum.stages import PITCHED_STAGE, RESEARCH_STAGES
from skills.startup_website_import.startup_website_import import startup_website_import

from skills.application_feedback.application_feedback import application_feedback
from skills.captable.captable import captable
from skills.captable_build.captable_build import captable_build
from skills.cla_review.cla_review import cla_review
from skills.dd_checks.dd_checks import dd_checks
from skills.dd_priorities.dd_priorities import dd_priorities
from skills.sha_review.sha_review import sha_review
from skills.submission_ready.submission_ready import submission_ready
from skills.investor_profile.investor_profile import investor_profile
from skills.person_profile.person_profile import person_profile
from skills.persons_in_dataset.persons_in_dataset import persons_in_dataset
from skills.skill_spec import NameList, Number, SkillInput, SkillSpec, Text
from skills.startup_profile.startup_profile import startup_profile
from skills.startup_sector import startup_sector
from skills.startup_traction.startup_traction import startup_traction
from skills.suggested_startups.suggested_startups import suggested_startups
from skills.team_profile.team_profile import team_profile
from skills.team_profile_revised.team_profile_revised import team_profile_revised


# Inputs that several skills share.
STARTUP = Text(name="startup", argument="startup_name", short="s", required=True, help="Name of the startup.")


def _ranking_filters(people: str) -> tuple[SkillInput, ...]:
    return (
        NameList(name="include", argument=f"target_{people}", short="i", help=f"Comma-separated {people} to restrict the ranking to."),
        NameList(name="exclude", argument=f"exclude_{people}", short="x", help=f"Comma-separated {people} to leave out."),
        Number(name="top_k", short="k", default=16, minimum=1, help=f"Number of {people} to return."),
    )


# The central table of skills. Bulk refresh runs independent work in this order.
SKILL_REGISTRY = {
    "startup_website_import": SkillSpec(
        func=startup_website_import,
        domains=frozenset({"startups"}),
        mandatory_stages=RESEARCH_STAGES,
        prepares_sources=True,
    ),
    "startup_profile": SkillSpec(
        func=startup_profile,
        domains=frozenset({"startups"}),
        depends_on=("startup_sector",),
        mandatory_stages=frozenset({"*"}),
        excluded_mandatory_stages=frozenset({"Application"}),
    ),
    "startup_sector": SkillSpec(
        func=startup_sector,
        domains=frozenset({"startups", "generated"}),
        mandatory_stages=frozenset({"*"}),
    ),
    "persons_in_dataset": SkillSpec(
        func=persons_in_dataset,
        domains=frozenset({"startups", "community"}),
        mandatory_stages=frozenset({"*"}),
        excluded_mandatory_stages=frozenset({"Application"}),
    ),
    "person_profile": SkillSpec(
        func=person_profile,
        domains=frozenset({"startups", "community"}),
        depends_on=("persons_in_dataset",),
    ),
    "team_profile": SkillSpec(
        func=team_profile,
        domains=frozenset({"startups"}),
        depends_on=("startup_profile", "person_profile"),
    ),
    "team_profile_revised": SkillSpec(
        func=team_profile_revised,
        domains=frozenset({"startups"}),
        depends_on=("startup_profile", "person_profile"),
    ),
    "startup_traction": SkillSpec(
        func=startup_traction,
        domains=frozenset({"startups"}),
        depends_on=("startup_profile",),
        mandatory_stages=frozenset({PITCHED_STAGE, None}),
    ),
    "dd_checks": SkillSpec(
        func=dd_checks,
        domains=frozenset({"startups"}),
        depends_on=("startup_profile",),
    ),
    "dd_priorities": SkillSpec(
        func=dd_priorities,
        domains=frozenset({"startups"}),
        depends_on=("dd_checks",),
    ),
    "sha_review": SkillSpec(
        func=sha_review,
        domains=frozenset({"startups"}),
    ),
    "captable_build": SkillSpec(
        func=captable_build,
        domains=frozenset({"startups"}),
    ),
    "captable": SkillSpec(
        func=captable,
        domains=frozenset({"startups"}),
        depends_on=("captable_build",),
    ),
    "cla_review": SkillSpec(
        func=cla_review,
        domains=frozenset({"startups"}),
    ),
    "submission_ready": SkillSpec(
        func=submission_ready,
        domains=frozenset({"startups"}),
        mandatory_stages=frozenset({"Application", "Under Review"}),
    ),
    "application_feedback": SkillSpec(
        func=application_feedback,
        domains=frozenset({"startups"}),
        depends_on=("submission_ready",),
        mandatory_stages=frozenset({"Application", "Under Review"}),
    ),
    "investor_profile": SkillSpec(
        func=investor_profile,
        domains=frozenset({"community"}),
        depends_on=("person_profile",),
    ),
    "expert_search": SkillSpec(
        summary="Rank relevant experts.",
        func="skills.expert_search.expert_search:expert_search",
        inputs=(STARTUP, *_ranking_filters("experts")),
        domains=frozenset({"startups"}),
        depends_on=("startup_profile", "investor_profile"),
    ),
    "potential_investors": SkillSpec(
        summary="Rank potential investors.",
        func="skills.potential_investors.potential_investors:potential_investors",
        inputs=(STARTUP, *_ranking_filters("investors")),
        domains=frozenset({"startups"}),
        depends_on=("startup_profile", "investor_profile"),
    ),
    "suggested_startups": SkillSpec(
        func=suggested_startups,
        domains=frozenset({"community"}),
        depends_on=("startup_profile", "investor_profile"),
    ),
}


def expand_skill_dependencies(target_skills: list[str]) -> list[str]:
    expanded = set()

    def add_with_dependencies(skill_name: str) -> None:
        if skill_name not in SKILL_REGISTRY:
            raise ValueError(f"Unknown bulk refresh skill: {skill_name}")
        if not SKILL_REGISTRY[skill_name].bulk_refresh:
            raise ValueError(f"Skill is not allowed in bulk refresh: {skill_name}")
        if skill_name in expanded:
            return
        for dependency in SKILL_REGISTRY[skill_name].depends_on:
            add_with_dependencies(dependency)
        expanded.add(skill_name)

    for skill_name in target_skills:
        add_with_dependencies(skill_name)
    return [name for name in SKILL_REGISTRY if name in expanded]
