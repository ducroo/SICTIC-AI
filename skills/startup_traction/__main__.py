from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("startup_traction", SKILL_REGISTRY["startup_traction"])

if __name__ == "__main__":
    app()
