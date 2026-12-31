from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("deep_dive_invitation", SKILL_REGISTRY["deep_dive_invitation"])

if __name__ == "__main__":
    app()
