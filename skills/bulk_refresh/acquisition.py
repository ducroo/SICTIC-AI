"""Collect existing provider jobs without launching or waiting for new work."""

from __future__ import annotations

import asyncio
from collections.abc import Collection

from lib.datasets.paths import dataset_location, dataset_raw_path
from lib.datasets.source import snapshot_source_files
from lib.infrastructure.logging import get_logger
from lib.people.linkedin import LinkedInResolver
from lib.storage import get_storage
from skills.import_companyresearch import collect_companyresearch

logger = get_logger(__name__)


def _linkedin_sources(dataset: str) -> dict[str, str]:
    return {
        source.filename: source.sha256
        for source in snapshot_source_files(get_storage(), f"{dataset_raw_path(dataset)}/linkedin")
    }


def _collect_linkedin(datasets: Collection[str]) -> tuple[set[str], dict[tuple[str, str], str]]:
    # Snapshot the whole checkpoint before collecting: one shared run can write
    # profiles into several registered dossiers.
    before = {}
    changed = set()
    errors = {}
    for dataset in datasets:
        try:
            before[dataset] = _linkedin_sources(dataset)
        except Exception as error:
            logger.exception("[%s] Cannot inspect LinkedIn sources", dataset)
            errors[(dataset, "linkedin-collection")] = str(error) or type(error).__name__
            changed.add(dataset)  # Let normal ingestion diagnose unreadable sources.
    for dataset in before:
        try:
            LinkedInResolver(dataset).collect_pending_profiles()
        except Exception as error:
            logger.exception("[%s] LinkedIn collection failed", dataset)
            errors[(dataset, "linkedin-collection")] = str(error) or type(error).__name__
    for dataset, sources in before.items():
        try:
            if _linkedin_sources(dataset) != sources:
                changed.add(dataset)
        except Exception as error:
            logger.exception("[%s] Cannot inspect collected LinkedIn sources", dataset)
            errors[(dataset, "linkedin-collection")] = str(error) or type(error).__name__
            changed.add(dataset)
    return changed, errors


async def collect_pending_sources(
    datasets: Collection[str], *, include_companyresearch: bool = False,
) -> tuple[set[str], dict[tuple[str, str], str]]:
    """Return changed datasets and isolated collection errors for this scope."""
    changed = set()
    errors = {}
    if include_companyresearch:
        startups = [name for name in datasets if dataset_location(name).domain == "startups"]
        if startups:
            try:
                results = await collect_companyresearch(startups)
                for result in results:
                    if result.error or result.status == "error":
                        errors[(result.startup, "companyresearch-collection")] = result.error or result.status
                    if result.status == "imported":
                        changed.add(result.startup)
            except Exception as error:
                logger.exception("CompanyResearch collection failed")
                errors.update({(name, "companyresearch-collection"): str(error) or type(error).__name__
                               for name in startups})
    linkedin_changed, linkedin_errors = await asyncio.to_thread(_collect_linkedin, datasets)
    changed.update(linkedin_changed)
    errors.update(linkedin_errors)
    return changed, errors
