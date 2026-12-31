from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("dd_priorities", SKILL_REGISTRY["dd_priorities"])

if __name__ == "__main__":
    app()
