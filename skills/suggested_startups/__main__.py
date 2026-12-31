from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("suggested_startups", SKILL_REGISTRY["suggested_startups"])

if __name__ == "__main__":
    app()
