from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import build_cli

app = build_cli("persons_in_dataset", SKILL_REGISTRY["persons_in_dataset"])

if __name__ == "__main__":
    app()
