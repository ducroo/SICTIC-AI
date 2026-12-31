from skills.potential_investors.definition import DEFINITION
from skills.skill_definition import build_cli

app = build_cli(DEFINITION)

if __name__ == "__main__":
    app()
