from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("sha_review", SKILL_REGISTRY["sha_review"])

if __name__ == "__main__":
    app()
