"""Definition of the expert_search skill for its CLI, the harness and bulk refresh."""

from skills.skill_definition import NameList, Number, SkillDefinition, Text

DEFINITION = SkillDefinition(
    name="expert_search",
    summary="Rank relevant experts.",
    run="skills.expert_search.expert_search:expert_search",
    inputs=(
        Text(name="startup", argument="startup_name", short="s", required=True, help="Name of the startup."),
        NameList(name="include", argument="target_experts", short="i", help="Comma-separated experts to restrict the ranking to."),
        NameList(name="exclude", argument="exclude_experts", short="x", help="Comma-separated experts to leave out."),
        Number(name="top_k", short="k", default=16, help="Number of experts to return."),
    ),
    domains=frozenset({"startups"}),
    depends_on=("startup_profile", "investor_profile"),
)
