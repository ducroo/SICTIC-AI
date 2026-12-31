from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("potential_investors", SKILL_REGISTRY["potential_investors"])

if __name__ == "__main__":
    app()
