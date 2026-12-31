from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("advocates", SKILL_REGISTRY["advocates"])

if __name__ == "__main__":
    app()
