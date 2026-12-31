import typer
from rich.console import Console
from rich.markdown import Markdown

from lib.cli import run_command
from lib.infrastructure.ai_text_generation import generate_markdown
from lib.infrastructure.logging import get_logger
from skills.skill_registry import SKILL_REGISTRY

logger = get_logger(__name__)


console = Console()
app = typer.Typer(help=SKILL_REGISTRY["llm_chat"].description)

@app.command()
def main(
    prompt: str = typer.Argument(..., help="The prompt/message you want to send to the LLM.")
):
    content = run_command(
        lambda: generate_markdown(prompt),
        logger=logger,
        error_prefix="Execution failed",
    )
    if content:
        console.print("\n")
        console.print(Markdown(content))
        console.print("\n")

if __name__ == "__main__":
    app()
