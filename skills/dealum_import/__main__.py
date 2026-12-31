import asyncio

import typer

from lib.startups.dealum import DealumReconciliationError
from skills.dealum_import.dealum_import import dealum_import
from skills.skill_registry import SKILL_REGISTRY

app = typer.Typer(help=SKILL_REGISTRY["dealum_import"].description)


@app.command()
def main(startup: str = typer.Argument(..., metavar="STARTUPS", help="Comma-separated startup names or codes.")):
    startups = [name.strip() for name in startup.split(",") if name.strip()]
    if not startups:
        raise typer.BadParameter("Provide at least one startup name.")

    failed = False
    for name in startups:
        try:
            result = asyncio.run(dealum_import(name))
        except DealumReconciliationError as error:
            typer.echo(f"Could not reconcile {name}: {error}", err=True)
            failed = True
            continue
        except Exception as error:
            typer.echo(f"Failed to import {name}: {error}", err=True)
            failed = True
            continue

        if not result.application_found:
            typer.echo(f"No Dealum application found for {name}.", err=True)
            failed = True
            continue

        typer.echo(
            f"Imported {result.dataset_slug}: changed={result.changed}, "
            f"applications={result.applications_imported}, "
            f"downloaded={result.downloaded_files}, skipped={result.skipped_files}, "
            f"step={result.step}"
        )
        if result.application_path:
            typer.echo(f"APPLICATION_PATH: {result.application_path}")
        if result.manifest_path:
            typer.echo(f"MANIFEST_PATH: {result.manifest_path}")
        if result.dealum_url:
            typer.echo(f"DEALUM_URL: {result.dealum_url}")

    if failed:
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
