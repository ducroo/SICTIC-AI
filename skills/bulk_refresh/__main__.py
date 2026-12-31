import typer
from typing import Optional

from lib.cli import run_command
from lib.infrastructure.logging import get_logger
from skills.bulk_refresh.bulk_refresh import bulk_refresh
from skills.skill_registry import SKILL_REGISTRY

logger = get_logger(__name__)
app = typer.Typer(help=SKILL_REGISTRY["bulk_refresh"].description)

@app.command()
def main(
    datasets: Optional[str] = typer.Option(
        None,
        "--dossiers",
        "-d",
        "--datasets",
        help=(
            "Comma-separated startup and community dossiers, or 'all'. "
            "Named missing startups are created for Application or always-active Dealum stages. "
            "Defaults to active dossiers, plus open unarchived applications when skills are omitted; "
            "all of them when --exclude is supplied."
        ),
    ),
    skills: Optional[str] = typer.Option(
        None,
        "--skills",
        "-s",
        help=(
            "Comma-separated root skills, or 'all'. "
            "Defaults to mandatory skills for each dossier's stage. "
            "Required dependencies are included automatically."
        ),
    ),
    exclude: Optional[str] = typer.Option(
        None,
        "--exclude",
        help="Comma-separated dossiers to exclude. Unknown names are rejected.",
    ),
):
    run_command(
        lambda: bulk_refresh(datasets=datasets, skills=skills, exclude=exclude),
        logger=logger,
        error_prefix="Bulk refresh failed",
    )

if __name__ == "__main__":
    app()
