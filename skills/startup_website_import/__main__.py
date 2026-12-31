from __future__ import annotations

import typer

from lib.cli import run_command
from lib.infrastructure.logging import get_logger
from skills.startup_website_import.startup_website_import import (
    startup_website_import,
)
from skills.skill_registry import SKILL_REGISTRY

logger = get_logger(__name__)
app = typer.Typer(help=SKILL_REGISTRY["startup_website_import"].description)


@app.command()
def main(
    startup_name: str = typer.Argument(..., metavar="STARTUP", help="Startup name for the dataset."),
    url: str | None = typer.Argument(None, help="Website URL; otherwise resolve from dataset evidence."),
    depth: int | None = typer.Option(None, "--depth", min=0, help="Internal crawl depth; default from shared configuration."),
    max_pages: int | None = typer.Option(
        None,
        "--max-pages",
        min=1,
        help="Maximum HTML pages to import.",
    ),
    include_documents: bool | None = typer.Option(
        None,
        "--documents/--no-documents",
        "--pdfs/--no-pdfs",
        help="Download supported linked documents; --pdfs/--no-pdfs is a compatibility alias.",
    ),
    max_documents: int | None = typer.Option(
        None,
        "--max-documents",
        "--max-pdfs",
        min=0,
        help="Maximum document files to download.",
    ),
    max_document_mb: int | None = typer.Option(
        None,
        "--max-document-mb",
        "--max-pdf-mb",
        min=1,
        help="Maximum size per downloaded response, in MB.",
    ),
    respect_robots: bool | None = typer.Option(
        None,
        "--respect-robots/--ignore-robots",
        help="Respect robots.txt when available.",
    ),
) -> None:
    result = run_command(
        lambda: startup_website_import(
            startup_name,
            url,
            depth=depth,
            max_pages=max_pages,
            include_documents=include_documents,
            max_documents=max_documents,
            max_document_mb=max_document_mb,
            respect_robots=respect_robots,
        ),
        logger=logger,
        error_prefix="Website import failed",
    )
    if result.skipped_reason:
        typer.echo(f"Skipped website for {result.dataset_slug}: {result.skipped_reason}")
        return
    typer.echo(f"Imported website for {result.dataset_slug}")
    typer.echo(f"WEBSITE_PATH: {result.website_path}")
    typer.echo(f"HTML_PAGES: {result.pages_saved}")
    typer.echo(f"PDFS: {result.pdfs_saved}")
    typer.echo(f"DOCUMENTS: {result.documents_saved}")
    typer.echo(f"LINKEDIN_URLS: {result.linkedin_urls_found}")
    typer.echo(f"LINKEDIN_URLS_PATH: {result.linkedin_urls_path}")
    typer.echo(f"FAILED_PAGES: {result.failed_pages}")
    typer.echo(f"LINK_MANIFEST: {result.link_manifest_path}")


if __name__ == "__main__":
    app()
