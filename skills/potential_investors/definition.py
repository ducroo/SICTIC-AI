"""Definition of the potential_investors skill for its CLI, the harness and bulk refresh."""

from skills.skill_definition import NameList, Number, SkillDefinition, Text

DEFINITION = SkillDefinition(
    name="potential_investors",
    summary="Rank potential investors.",
    run="skills.potential_investors.potential_investors:potential_investors",
    inputs=(
        Text(name="startup", argument="startup_name", short="s", required=True, help="Name of the startup."),
        NameList(name="include", argument="target_investors", short="i", help="Comma-separated investors to restrict the ranking to."),
        NameList(name="exclude", argument="exclude_investors", short="x", help="Comma-separated investors to leave out."),
        Number(name="top_k", short="k", default=16, help="Number of investors to return."),
    ),
    domains=frozenset({"startups"}),
    depends_on=("startup_profile", "investor_profile"),
)
