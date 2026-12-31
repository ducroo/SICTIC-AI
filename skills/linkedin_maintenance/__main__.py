from __future__ import annotations

import json
from pathlib import Path
from typing import Optional
from uuid import uuid4

import typer

from lib.cli import run_command
from lib.infrastructure.logging import get_logger
from lib.insights.locking import atomic_write
from lib.storage import LocalStorage, get_storage
from skills.linkedin_maintenance.maintenance import (
    diagnose_registry,
    import_profiles,
    missing_profile_urls,
    missing_profiles,
    retry_profiles,
    build_migration_plan,
    apply_migration_plan,
)
from skills.skill_registry import SKILL_REGISTRY

logger = get_logger(__name__)
app = typer.Typer(
    add_completion=False,
    help=SKILL_REGISTRY["linkedin_maintenance"].description,
)


@app.command()
def missing() -> None:
    result = run_command(missing_profiles, logger=logger)
    typer.echo("\n".join(missing_profile_urls(result)))


@app.command("import")
def import_command(
    file_path: str = typer.Argument(...),
    dataset: Optional[str] = typer.Option(None, "--dossier", "-d", "--dataset"),
) -> None:
    count = run_command(
        lambda: import_profiles(file_path, dataset),
        logger=logger,
    )
    typer.echo(f"Imported {count} LinkedIn profiles.")


@app.command()
def diagnose() -> None:
    result = run_command(diagnose_registry, logger=logger)
    typer.echo(json.dumps(result, indent=2))


@app.command()
def retry(
    linkedin_ids: str = typer.Option(..., "--linkedin-ids", help="Comma-separated failed profile IDs or URLs."),
) -> None:
    count = run_command(
        lambda: retry_profiles(linkedin_ids.split(",")), logger=logger,
    )
    typer.echo(f"Queued {count} LinkedIn profiles for retry; no scraping started.")


@app.command()
def migrate(
    root: Optional[Path] = typer.Option(None, "--root", help="Storage base containing storage/; defaults to configured application storage."),
    plan: Optional[Path] = typer.Option(None, "--plan", help="Preview JSON output, or saved preview to use with --apply."),
    apply: bool = typer.Option(False, "--apply", help="Apply the unchanged saved --plan, after backing up affected files."),
) -> None:
    """Preview or apply LinkedIn filename and manual roster migration."""
    if apply and plan is None:
        raise typer.BadParameter("--apply requires a saved --plan")
    storage = LocalStorage(root.expanduser().resolve()) if root else get_storage()
    if not storage.is_dir("storage"):
        raise typer.BadParameter("Storage base must contain a storage/ directory")
    plan_path = plan.expanduser().resolve() if plan else Path(get_storage().local_path(
        f"cache/linkedin_profile_migration/previews/{uuid4().hex}.json"
    ))
    if plan_path.is_relative_to(Path(storage.local_path("storage")).resolve()):
        raise typer.BadParameter("Store the plan outside the active storage/ tree")

    def run():
        if apply:
            preview = json.loads(plan_path.read_text(encoding="utf-8"))
            result = apply_migration_plan(preview, storage=storage)
        else:
            preview = build_migration_plan(storage=storage)
            atomic_write(plan_path, json.dumps(preview, indent=2) + "\n")
            result = None
        return {"plan": str(plan_path), "summary": preview["summary"],
                "conflicts": preview["conflicts"], "result": result}

    result = run_command(run, logger=logger)
    typer.echo(json.dumps(result, indent=2))
    if result["conflicts"]:
        raise typer.Exit(code=2)


if __name__ == "__main__":
    app()
