"""The central table of skills.

Bulk refresh, the harness and the direct CLIs read it. Workflows are named as
text so that reading the table does not import them.
"""

from dataclasses import replace
from typing import Any

from lib.startups.dealum.stages import PITCHED_STAGE, RESEARCH_STAGES
from skills.skill_spec import (
    Decimal,
    Flag,
    NameList,
    Number,
    Parsed,
    ParsedList,
    RepeatedNameList,
    SkillInput,
    SkillSpec,
    Text,
    TextFile,
    TextList,
)

STARTUPS = frozenset({"startups"})
COMMUNITY = frozenset({"community"})
SCREENING_STAGES = frozenset({"Application", "Under Review"})
LINKEDIN_REQUESTS = "can order missing LinkedIn profiles from Apify."


# Inputs that several skills share. `argument` is the workflow's parameter name.
def _startup(argument: str = "startup", **options: Any) -> Text:
    return Text(name="startup", argument=argument, short="s", required=True, help="Name of the startup.", **options)


def _dossier(argument: str = "dataset_name", *, aliases: tuple[str, ...] = (), **options: Any) -> Text:
    return Text(**{
        "name": "dossier", "argument": argument, "short": "d", "aliases": ("--dataset", *aliases), "required": True,
        "help": "Name of the dossier.", "label": "dossier", **options,
    })


def _ranking_filters(people: str) -> tuple[SkillInput, ...]:
    return (
        NameList(name="include", argument=f"target_{people}", short="i", allow_blank=True, allow_all=True, help=f"Comma-separated {people} to restrict the ranking to; 'all' or omitted ranks everyone."),
        NameList(name="exclude", argument=f"exclude_{people}", short="x", allow_blank=True, help=f"Comma-separated {people} to leave out."),
        Number(name="top_k", short="k", default=16, minimum=1, help=f"Number of {people} to return."),
    )


DATASET_ALIASES = ("--dataset", "-d")
# For skills that save a generated report and reuse it. The workflow regenerates
# its own files only: prerequisites and manual files are used as they are.
FORCE_REFRESH = Flag(
    name="force_refresh",
    help="Generate the report again although the stored one is current. Prerequisites are reused and manual files kept.",
)
FORCE_REFRESH_OR_FRESH = replace(FORCE_REFRESH, aliases=("--fresh",))


# Bulk refresh runs independent work in this order.
SKILL_REGISTRY = {
    "startup_website_import": SkillSpec(
        summary="Import a startup's public website into its dossier.",
        func="skills.startup_website_import.startup_website_import:startup_website_import",
        domains=STARTUPS,
        mandatory_stages=RESEARCH_STAGES,
        prepares_sources=True,
    ),
    "startup_profile": SkillSpec(
        summary="Generate a startup profile.",
        func="skills.startup_profile.startup_profile:startup_profile",
        inputs=(_startup(), FORCE_REFRESH),
        domains=STARTUPS,
        depends_on=("startup_sector",),
        mandatory_stages=frozenset({"*"}),
        excluded_mandatory_stages=frozenset({"Application"}),
    ),
    "startup_sector": SkillSpec(
        summary="Classify with one provider taxonomy.",
        func="skills.startup_sector.startup_sector:startup_sector",
        inputs=(
            _startup(),
            Text(name="provider", default="dealum", label="dealum", help="dealum, dealroom, pitchbook or startupticker."),
            FORCE_REFRESH,
        ),
        domains=frozenset({"startups", "generated"}),
        mandatory_stages=frozenset({"*"}),
    ),
    "persons_in_dataset": SkillSpec(
        summary="Discover the editable person roster.",
        func="skills.persons_in_dataset.persons_in_dataset:persons_in_dataset",
        inputs=(_dossier(), FORCE_REFRESH),
        side_effects=LINKEDIN_REQUESTS,
        domains=frozenset({"startups", "community"}),
        mandatory_stages=frozenset({"*"}),
        excluded_mandatory_stages=frozenset({"Application"}),
    ),
    "person_profile": SkillSpec(
        summary="Generate person profiles.",
        func="skills.person_profile.person_profile:person_profile",
        inputs=(
            _dossier(),
            NameList(
                name="include", argument="names", short="i", aliases=("--persons", "--person", "-p"),
                explicit=True, allow_all=True, also_positional=True, label="names|all",
                help="Comma-separated person names, or 'all' for everyone in the roster.",
            ),
            FORCE_REFRESH,
        ),
        side_effects=LINKEDIN_REQUESTS,
        domains=frozenset({"startups", "community"}),
        depends_on=("persons_in_dataset",),
    ),
    "team_profile": SkillSpec(
        summary="Generate a team profile.",
        func="skills.team_profile.team_profile:team_profile",
        inputs=(_startup("startup_name"), FORCE_REFRESH),
        side_effects=LINKEDIN_REQUESTS,
        domains=STARTUPS,
        depends_on=("startup_profile", "person_profile"),
    ),
    "team_profile_revised": SkillSpec(
        summary="Assess team checklists and synthesize each category.",
        func="skills.team_profile_revised.team_profile_revised:team_profile_revised",
        inputs=(_startup("startup_name", aliases=DATASET_ALIASES), FORCE_REFRESH),
        side_effects=LINKEDIN_REQUESTS,
        domains=STARTUPS,
        depends_on=("startup_profile", "person_profile"),
    ),
    "startup_traction": SkillSpec(
        summary="Summarize commercial traction.",
        func="skills.startup_traction.startup_traction:startup_traction",
        inputs=(_startup("startup_name"), FORCE_REFRESH),
        domains=STARTUPS,
        depends_on=("startup_profile",),
        mandatory_stages=frozenset({PITCHED_STAGE, None}),
    ),
    "dd_checks": SkillSpec(
        summary="Run due-diligence checks.",
        func="skills.dd_checks.dd_checks:dd_checks",
        inputs=(_startup(), FORCE_REFRESH),
        domains=STARTUPS,
        depends_on=("startup_profile",),
    ),
    "dd_priorities": SkillSpec(
        summary="Prioritize an existing DD checks report.",
        func="skills.dd_priorities.dd_priorities:dd_priorities",
        inputs=(_startup(), FORCE_REFRESH),
        domains=STARTUPS,
        depends_on=("dd_checks",),
    ),
    "sha_review": SkillSpec(
        summary="Review a startup Shareholders' Agreement.",
        func="skills.sha_review.sha_review:sha_review",
        inputs=(_startup("dataset_name", aliases=DATASET_ALIASES), FORCE_REFRESH),
        domains=STARTUPS,
    ),
    "captable_build": SkillSpec(
        summary="Build consolidated cap-table/CLA JSON.",
        func="skills.captable_build.captable_build:captable_build",
        inputs=(_startup("dataset_name", aliases=DATASET_ALIASES), FORCE_REFRESH_OR_FRESH),
        domains=STARTUPS,
    ),
    "captable": SkillSpec(
        summary="Capitalization data, scenarios and commentary as Markdown.",
        func="skills.captable.captable:captable",
        inputs=(
            _startup("dataset_name", aliases=DATASET_ALIASES),
            Decimal(name="pre_money", help="Hypothetical round pre-money valuation."),
            Decimal(name="investment", help="Hypothetical round size."),
            ParsedList(
                name="fx_rate", argument="fx_rates", parser="skills.captable.captable:parse_fx_rates", label="CUR=RATE",
                help="FX rate for a loan currency: units of the scenario currency per 1 CUR (e.g. USD=0.88). "
                     "Repeatable; required for every loan currency that differs from the scenario currency.",
            ),
            Text(name="currency", label="CUR", help="Scenario currency (default: the loans' common currency, else CHF)."),
            FORCE_REFRESH,
        ),
        domains=STARTUPS,
        depends_on=("captable_build",),
    ),
    "cla_review": SkillSpec(
        summary="Review one CLA term sheet from the lender's side.",
        func="skills.cla_review.cla_review:cla_review",
        inputs=(
            _startup("dataset_name", aliases=DATASET_ALIASES),
            Text(name="document", label="f", help="Data-room path of the term sheet; omitted, the model selects the most recent one."),
            Decimal(name="ticket", help="The member's own loan amount in the term sheet currency; omitted, an evidenced minimum or a labelled assumption is used."),
            FORCE_REFRESH_OR_FRESH,
        ),
        domains=STARTUPS,
    ),
    "submission_ready": SkillSpec(
        summary="Check in-scope application completeness and eligibility.",
        func="skills.submission_ready.submission_ready:submission_ready",
        inputs=(
            TextList(
                name="startups", short="s", aliases=("--startup",), positional=True,
                help="Startup name. Repeatable; omit to process all Application and Under Review submissions.",
            ),
            FORCE_REFRESH,
        ),
        domains=STARTUPS,
        mandatory_stages=SCREENING_STAGES,
    ),
    "application_feedback": SkillSpec(
        summary="Draft feedback for one startup with a fresh submission review.",
        func="skills.application_feedback.application_feedback:application_feedback",
        inputs=(
            _startup(),
            Text(
                name="email", default="send", choices=("off", "dry-run", "send"),
                help="Send to the configured reviewers, or save the draft only with off or dry-run.",
            ),
        ),
        side_effects="emails the configured reviewers, unless --email is off or dry-run.",
        harness=False,
        domains=STARTUPS,
        depends_on=("submission_ready",),
        mandatory_stages=SCREENING_STAGES,
    ),
    "investor_profile": SkillSpec(
        summary="Build investor profiles.",
        func="skills.investor_profile.investor_profile:investor_profile",
        inputs=(
            _dossier("source_dataset", required=False, default="sictic-members", aliases=("--source-dataset",)),
            NameList(name="persons", argument="names", short="p", aliases=("--person",), help="Comma-separated person names; omit for all members."),
        ),
        domains=COMMUNITY,
        depends_on=("person_profile",),
    ),
    "expert_search": SkillSpec(
        summary="Rank relevant experts.",
        func="skills.expert_search.expert_search:expert_search",
        inputs=(_startup("startup_name"), *_ranking_filters("experts"), FORCE_REFRESH),
        domains=STARTUPS,
        depends_on=("startup_profile", "investor_profile"),
    ),
    "potential_investors": SkillSpec(
        summary="Rank potential investors.",
        func="skills.potential_investors.potential_investors:potential_investors",
        inputs=(_startup("startup_name"), *_ranking_filters("investors"), FORCE_REFRESH),
        domains=STARTUPS,
        depends_on=("startup_profile", "investor_profile"),
    ),
    "suggested_startups": SkillSpec(
        summary="Suggest startups for investors.",
        func="skills.suggested_startups.suggested_startups:suggested_startups",
        inputs=(
            RepeatedNameList(name="startups", short="s", label="a,b", help="Comma-separated or repeated startup names; omit to rank all startup dossiers."),
            NameList(
                name="include", argument="investors", short="i", aliases=("--investors", "--investor"), allow_all=True,
                help="Comma-separated names or LinkedIn IDs of the investors to suggest startups for; 'all' or omitted selects everyone eligible.",
            ),
            Number(
                name="top_k", argument="max_startups", short="k", aliases=("--max-startups", "-m"), default=16, minimum=1,
                help="Number of startups to return per investor.",
            ),
        ),
        domains=COMMUNITY,
        depends_on=("startup_profile", "investor_profile"),
    ),
    # The skills below never run in bulk refresh.
    "advocates": SkillSpec(
        summary="Rank event advocates.",
        func="skills.advocates.advocates:advocates",
        inputs=(
            Text(name="event", argument="event_name", short="e", required=True, help="Short name of the event."),
            Text(
                name="description", argument="event_description", required=True, positional=False,
                help="Description of the event and the skills it needs.",
            ),
            *_ranking_filters("members"),
        ),
        bulk_refresh=False,
    ),
    "recruiting": SkillSpec(
        summary="Assess recruitment applicants.",
        func="skills.recruiting.recruiting:recruiting",
        inputs=(
            _dossier(),
            Text(name="criteria", help="Job advert or criteria text."),
            TextFile(name="criteria_file", argument="criteria", help="UTF-8 text or Markdown file with the job advert or criteria."),
            FORCE_REFRESH,
        ),
        side_effects=LINKEDIN_REQUESTS,
        bulk_refresh=False,
    ),
    "member_preferences": SkillSpec(
        summary="Return member communication preferences.",
        func="skills.member_preferences.member_preferences:member_preferences",
        inputs=(_dossier(required=False, default="sictic-members"),),
        render="skills.member_preferences.member_preferences:render_member_preferences",
        bulk_refresh=False,
    ),
    "deep_dive_invitation": SkillSpec(
        summary="Create a review-only deep-dive invitation draft.",
        func="skills.deep_dive_invitation.deep_dive_invitation:deep_dive_invitation",
        inputs=(
            _startup(positional=False, words=True, label="name"),
            Parsed(
                name="founders", parser="skills.deep_dive_invitation.deep_dive_invitation:parse_people_csv", words=True,
                label="contacts", help="Comma-separated founders as Name <email>, email, or name.",
            ),
            Parsed(
                name="investors", parser="skills.deep_dive_invitation.deep_dive_invitation:parse_people_csv", words=True,
                label="contacts", help="Comma-separated investors as Name <email>, email, or name.",
            ),
            FORCE_REFRESH,
        ),
        bulk_refresh=False,
    ),
    "pitch_deck_review": SkillSpec(
        summary="Review a pitch deck against the published SICTIC criteria.",
        func="skills.pitch_deck_review.pitch_deck_review:pitch_deck_review",
        inputs=(_dossier(), FORCE_REFRESH),
        bulk_refresh=False,
    ),
    "dataroom_review": SkillSpec(
        summary="Review a data-room dossier against SICTIC due-diligence document topics.",
        func="skills.dataroom_review.dataroom_review:dataroom_review",
        inputs=(_dossier(), FORCE_REFRESH),
        bulk_refresh=False,
    ),
    "dealum_import": SkillSpec(
        summary="Import startup data from Dealum.",
        func="skills.dealum_import.dealum_import:dealum_import",
        inputs=(_startup(),),
        render="skills.dealum_import.dealum_import:render_import",
        bulk_refresh=False,
    ),
    "import_companyresearch": SkillSpec(
        summary="Import CompanyResearch or collect pending reports.",
        func="skills.import_companyresearch.import_companyresearch:import_companyresearch",
        inputs=(
            Text(name="startup", positional=True, help="Destination startup; omit to collect pending reports only."),
            Text(name="uid", label="UID", help="Explicit Swiss UID; bypasses discovery."),
            Text(name="company_name", label="NAME", help="Name to use for registry lookup."),
        ),
        side_effects="orders company research from CompanyResearch.",
        render="skills.import_companyresearch.import_companyresearch:render_results",
        bulk_refresh=False,
    ),
    # These skills have their own command line.
    "dataset_chat": SkillSpec(summary="Search a dossier's datasets or ask them a question.", bulk_refresh=False),
    "ranking": SkillSpec(summary="Rank people against an objective.", bulk_refresh=False),
    "llm_chat": SkillSpec(summary="Send one prompt to the configured model.", bulk_refresh=False),
    "harness": SkillSpec(summary="Run skills through slash commands.", bulk_refresh=False),
    "captable_analysis": SkillSpec(summary="Compatibility alias for /captable.", bulk_refresh=False),
    "bulk_refresh": SkillSpec(
        summary="Update dossier states and incrementally refresh stage-mandatory or selected skills.",
        side_effects="those of the skills it runs, which can include email to reviewers and LinkedIn orders.",
        bulk_refresh=False,
    ),
    "dataset_maintenance": SkillSpec(summary="Older name of dossier_maintenance.", bulk_refresh=False),
    "dossier_maintenance": SkillSpec(summary="Maintain dossier storage and the search index.", bulk_refresh=False),
    "linkedin_maintenance": SkillSpec(summary="Maintain stored LinkedIn profiles.", bulk_refresh=False),
    "send_gmail": SkillSpec(
        summary="Convert a Markdown insight to email HTML.",
        side_effects="none from this command; the skill's instructions send the result by email with gws.",
        bulk_refresh=False,
    ),
    # These skills are instructions only.
    "comparison_benchmarks": SkillSpec(summary="Compare alternative implementations of a skill.", bulk_refresh=False),
    "standards_and_architecture": SkillSpec(summary="Coding standards and architecture of this repository.", bulk_refresh=False),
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
