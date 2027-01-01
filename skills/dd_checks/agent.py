"""DD checks and priorities written by an agent with tools scoped to one startup's data room.

The agent decides the product type, assesses every check of the DD checklists
and writes the priorities. The shared ChecklistReview records and validates
the checks and keeps the results of manual chapter audits; this module adds
the product type, which selects the checklists, and the priorities. The
OpenAI Agents SDK runs the agent loop; its wiring in agent_runner.py is
imported only for a run. The chapter audits, the report and the priorities
are saved in the formats of the pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from lib.batch_audit.agent_review import ChecklistReview, run_checklist_review
from lib.batch_audit.checklist import Checklist, parse_checklist
from lib.batch_audit.rendering import json_to_markdown_table
from lib.datasets.data_room import DataRoom
from lib.infrastructure.logging import get_logger
from lib.insights import InsightFile
from lib.insights.held import save_when_finished
from lib.model_config import llm_model
from lib.startups.dealum.manifest import read_manifest
from skills.dd_checks.dd_checks import (
    agent_config_key,
    checklist_chapters_and_types,
    select_checklists,
    top_findings_section,
)

logger = get_logger(__name__)


@dataclass(kw_only=True)
class DdReview(ChecklistReview):
    """State of one DD run: the product type, the selected checklists, the results and the priorities."""

    AUDIT_SKILL = "dd_checks"
    FINAL_TOOL = "submit_priorities"
    FINAL_NAME = "priorities"
    SUMMARY_FIELDS = ("importance",)
    TITLED_CHECKLISTS = True
    ASSESS_HINT = "Assess them with assess_checklist, then submit the priorities."
    NO_CHECKLISTS = "No checklists selected yet; the product type must be decided first."

    dd_config: dict[str, Any]
    product_type: str | None = None
    # Chapter key of each selected checklist, in the order of `checklists`, for example "7_product".
    chapter_keys: list[str] = field(default_factory=list)
    priorities: str | None = None

    def final_submitted(self) -> bool:
        return self.priorities is not None

    def withdraw_final(self) -> None:
        self.priorities = None

    def product_types(self) -> set[str]:
        return checklist_chapters_and_types(self.dd_config)[1]

    def get_checklists(self, product_type: str) -> str:
        """Select the checklists of the product type and record their manual audits."""
        normalized = product_type.strip().casefold()
        allowed = sorted(self.product_types())
        if normalized not in allowed:
            return f"Unknown product type {product_type!r}. Use one of: {', '.join(allowed)}."
        if normalized != self.product_type or not self.checklists:
            if any(number not in self.manual_checks for number in self.results):
                return (
                    f"Checks were already recorded for product type {self.product_type!r}; "
                    "the product type cannot change now."
                )
            chapters = checklist_chapters_and_types(self.dd_config)[0]
            selected = select_checklists(self.dd_config, chapters, normalized)
            self.product_type = normalized
            self.chapter_keys = [chapter for chapter, _markdown in selected]
            self.checklists = [parse_checklist(markdown) for _chapter, markdown in selected]
            self.results, self.manual_checks, self.manual_audits = {}, set(), {}
            self.load_manual_audits()
        lines = [f"Product type: {normalized}. Assess these checklists:"]
        for checklist in self.checklists:
            count = sum(len(chapter.checks) for chapter in checklist.chapters)
            manual = "; recorded by a manual audit" if checklist.title in self.manual_audits else ""
            lines.append(f"- {checklist.title} ({count} checks{manual})")
        return "\n".join(lines)

    def find_checklist(self, title: str) -> Checklist | None:
        """Return the selected checklist with this title or chapter key."""
        wanted = title.strip().casefold()
        for chapter, checklist in zip(self.chapter_keys, self.checklists):
            if wanted in {checklist.title.casefold(), chapter.casefold()}:
                return checklist
        return None

    def submit_priorities(self, markdown: str) -> str:
        if not markdown.strip():
            return "The priorities are empty; submit the complete Markdown."
        missing = self.missing_checks()
        if not self.checklists or missing:
            return f"Record all checks first; {len(missing)} checks are still open."
        self.priorities = markdown.strip()
        return "Priorities saved."

    def follow_up_message(self) -> str | None:
        if not self.checklists:
            return "Decide the product type with get_checklists, then continue the review."
        return super().follow_up_message()


def _startup_name(startup_slug: str, fallback: str) -> str:
    name = read_manifest(startup_slug).get("startup")
    return " ".join(str(name).split()) if name else fallback


async def agent_dd_checks(
    startup_slug: str,
    startup: str,
    config: dict[str, Any],
    *,
    force_refresh: bool = False,
) -> list[InsightFile]:
    """Return the agent's DD report; run the agent unless the report and priorities are reusable.

    A run saves the report `dd_checks-<startup>-<model>.md`, the priorities
    `dd_priorities-<startup>-<model>.md` and the chapter audits. A manual report
    is returned without a run. A manual chapter audit takes precedence over the
    agent's assessment of that checklist. The dataset must be prepared and
    synchronized.

    Args:
        startup_slug: Canonical slug of the startup's dataset.
        startup: Startup name as given by the caller, used when the Dealum
            manifest has no name.
        config: The complete repository configuration.
        force_refresh: Run the agent although its report is reusable.
    """
    dd_config = config["dd_checks"]
    model = llm_model()
    config_key = agent_config_key(config, startup_slug)
    report = InsightFile(startup_slug, "dd_checks", model, config_key=config_key)
    priorities = InsightFile(startup_slug, "dd_priorities", model, config_key=config_key)
    reusable = report.find(selection="manual" if force_refresh else "reusable")
    if reusable is not None and (
        reusable.model == "manual" or priorities.find(selection="reusable") is not None
    ):
        return [reusable]

    settings = dd_config["settings"]["agent"]
    data_room = DataRoom.for_startup(startup_slug, settings)
    if not data_room.parsed_paths:
        raise ValueError(f"{startup_slug} has no parsed documents to review.")
    startup_name = _startup_name(startup_slug, startup)
    review = DdReview(
        startup=startup_name,
        data_room=data_room,
        dd_config=dd_config,
        response_schema=dd_config["audit_response_schema"],
    )
    # Imported only for a run, so tests can replace the SDK wiring.
    from skills.dd_checks.agent_runner import run_review

    await run_checklist_review(review, run_review, config, agent_name="DD agent")

    with save_when_finished(force_refresh):
        audits = review.save_audits(model, config_key)
        sections = [
            f"## Chapter: {chapter}\n\n{json_to_markdown_table(audit)}\n"
            for chapter, audit in zip(review.chapter_keys, audits)
        ]
        report.save(
            f"# M&A Due Diligence Checks for {startup_name}\n\n"
            f"**Product type:** {review.product_type}\n\n"
            + "\n\n".join([top_findings_section(audits, dd_config), *sections])
            + "\n"
        )
        priorities.save(review.priorities + "\n")
    return [report]
