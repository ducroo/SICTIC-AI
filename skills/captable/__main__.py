from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("captable", SKILL_REGISTRY["captable"], command="run")

if __name__ == "__main__":
    app()
