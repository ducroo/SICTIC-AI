from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("submission_ready", SKILL_REGISTRY["submission_ready"])

if __name__ == "__main__":
    app()
