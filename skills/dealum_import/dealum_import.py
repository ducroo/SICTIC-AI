from __future__ import annotations

from lib.startups.dealum import DealumImportResult, import_startup_from_dealum


async def dealum_import(startup: str) -> DealumImportResult:
    return import_startup_from_dealum(startup)


def render_import(result: DealumImportResult) -> str:
    """Summarize an import for the harness."""
    if not result.application_found:
        return f"No Dealum application found for {result.startup}."
    return (
        f"Imported {result.dataset_slug}: changed={result.changed}, "
        f"downloaded={result.downloaded_files}, skipped={result.skipped_files}, "
        f"step={result.step}\n"
        f"APPLICATION_PATH: {result.application_path}\n"
        f"MANIFEST_PATH: {result.manifest_path}"
    )
