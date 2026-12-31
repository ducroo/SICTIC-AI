from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("startup_sector", SKILL_REGISTRY["startup_sector"])

if __name__ == "__main__":
    app()
