from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("team_profile_revised", SKILL_REGISTRY["team_profile_revised"])

if __name__ == "__main__":
    app()
