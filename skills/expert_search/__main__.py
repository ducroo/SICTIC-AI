from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("expert_search", SKILL_REGISTRY["expert_search"])

if __name__ == "__main__":
    app()
