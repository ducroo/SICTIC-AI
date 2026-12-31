from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("dataroom_review", SKILL_REGISTRY["dataroom_review"])

if __name__ == "__main__":
    app()
