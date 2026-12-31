from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("recruiting", SKILL_REGISTRY["recruiting"])

if __name__ == "__main__":
    app()
