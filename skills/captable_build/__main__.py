import json

import typer

from lib.cli import run_command, format_insights
from lib.infrastructure.logging import get_logger
from skills.captable_build.captable_build import (
    aggregate,
    assess,
    captable_build,
    classify,
    extract,
    table,
)
from skills.skill_registry import FORCE_REFRESH, SKILL_REGISTRY

logger = get_logger(__name__)
app = typer.Typer(help=SKILL_REGISTRY["captable_build"].description)


@app.command("classify")
def classify_cmd(
    dataset_name: str = typer.Option(
        ..., "--startup", "--dataset", "-s", "-d", help="Target startup dataset name."
    ),
):
    """Classify every document of the dataset (stage 1)."""
    result = run_command(
        lambda: classify(dataset_name),
        logger=logger,
        error_prefix="Classification failed",
    )
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))


@app.command("extract")
def extract_cmd(
    dataset_name: str = typer.Option(
        ..., "--startup", "--dataset", "-s", "-d", help="Target startup dataset name."
    ),
):
    """Extract terms from every classified CLA document (stage 2)."""
    result = run_command(
        lambda: extract(dataset_name),
        logger=logger,
        error_prefix="CLA extraction failed",
    )
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))


@app.command("assess")
def assess_cmd(
    dataset_name: str = typer.Option(
        ..., "--startup", "--dataset", "-s", "-d", help="Target startup dataset name."
    ),
):
    """Deterministically assess every extracted CLA (stage 3)."""
    result = run_command(
        lambda: assess(dataset_name),
        logger=logger,
        error_prefix="CLA assessment failed",
    )
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))


@app.command("aggregate")
def aggregate_cmd(
    dataset_name: str = typer.Option(
        ..., "--startup", "--dataset", "-s", "-d", help="Target startup dataset name."
    ),
):
    """Aggregate all extracted CLAs of the dataset (stage 4)."""
    result = run_command(
        lambda: aggregate(dataset_name),
        logger=logger,
        error_prefix="CLA aggregation failed",
    )
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))


@app.command("table")
def table_cmd(
    dataset_name: str = typer.Option(
        ..., "--startup", "--dataset", "-s", "-d", help="Target startup dataset name."
    ),
):
    """Extract cap table, share register, and pools (stage 5)."""
    result = run_command(
        lambda: table(dataset_name),
        logger=logger,
        error_prefix="Table extraction failed",
    )
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))


@app.command("build")
def build_cmd(
    dataset_name: str = typer.Option(
        ..., "--startup", "--dataset", "-s", "-d", help="Target startup dataset name."
    ),
    force_refresh: bool = typer.Option(
        False, "--force-refresh", "--fresh", help=FORCE_REFRESH.help
    ),
    model: str = typer.Option(
        None,
        "--model",
        help=(
            "LLM override for this run (e.g. gemini/gemini-3.5-flash-lite "
            "for cheap smoke tests; results are lower quality — do not use "
            "for real due-diligence output)."
        ),
    ),
):
    """Run the full pipeline, stages 1-7."""
    if model:
        import os

        os.environ["LLM_MODEL"] = model
        logger.warning("LLM override for this run: %s", model)
    result = run_command(
        lambda: captable_build(dataset_name, force_refresh=force_refresh),
        logger=logger,
        error_prefix="Build failed",
    )
    typer.echo(format_insights(result))


if __name__ == "__main__":
    app()
