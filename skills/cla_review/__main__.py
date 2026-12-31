from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("cla_review", SKILL_REGISTRY["cla_review"])

if __name__ == "__main__":
    app()
