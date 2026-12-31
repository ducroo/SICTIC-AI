from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("application_feedback", SKILL_REGISTRY["application_feedback"])

if __name__ == "__main__":
    app()
