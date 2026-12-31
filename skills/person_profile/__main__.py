from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("person_profile", SKILL_REGISTRY["person_profile"])

if __name__ == "__main__":
    app()
