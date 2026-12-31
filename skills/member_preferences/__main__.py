from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("member_preferences", SKILL_REGISTRY["member_preferences"])

if __name__ == "__main__":
    app()
