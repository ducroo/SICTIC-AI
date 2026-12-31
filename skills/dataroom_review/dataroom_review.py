from __future__ import annotations

from lib.datasets.conversion import format_ignored_documents_section
from lib.datasets.paths import find_dataset_location
from lib.infrastructure.logging import get_logger
from lib.insights import InsightResult
from skills.dd_checks.dd_checks import assess_dd_dataset

logger = get_logger(__name__)

_INTRO = """# Data-room review

This checks an uploaded data room against the document topics in SICTIC's published due diligence checklist (Business and Product Overview, Company, Team, Financial Situation, Customers, Intellectual Property / Data Protection / Security, and Software Development and Production). The assessment uses SICTIC's operational chapter checklists, which expand those topics and select product-type variants when the dossier supports it.

Status meanings follow the shared due-diligence audit:

- Fine / Sufficient / Borderline / Critical describe how the available documents answer each check.
- Not Found means the dossier does not address the check.

Files that could not be converted are listed in the report and treated as missing evidence for related checks. This is a document check. It is not an investment decision.
"""


def _with_ignored_documents(content: str, dataset_slug: str) -> str:
    section = format_ignored_documents_section(dataset_slug)
    if not section:
        return content
    marker = "**Product type:**"
    if marker in content:
        return content.replace(marker, f"{section}\n{marker}", 1)
    return content.rstrip() + "\n\n" + section


async def dataroom_review(dataset_name: str, *, force_refresh: bool = False) -> InsightResult:
    """Assess data-room documents in a dataset and save one Markdown report."""
    location = find_dataset_location(dataset_name)
    if location is None:
        raise FileNotFoundError(
            f"Dataset {dataset_name!r} was not found. Upload the data room first."
        )
    insights = await assess_dd_dataset(
        location.slug,
        display_name=dataset_name,
        skill_name="dataroom_review",
        report_title="Data-room review",
        report_preamble=_INTRO,
        force_refresh=force_refresh,
    )
    report = insights[0]
    if report.model == "manual":
        return [report]
    cleaned = "\n".join(
        line
        for line in report.content().splitlines()
        if not line.startswith("**Model:**")
    ) + "\n"
    cleaned = _with_ignored_documents(cleaned, location.slug)
    if cleaned != report.content():
        report.save(cleaned)
    logger.info("Saved data-room review for %s at %s", location.slug, report.path)
    return [report]
