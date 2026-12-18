"""Submission screening by an agent with tools limited to one application's documents.

The agent reads the selected Dealum application, assesses every check of the
submission checklist and proposes the action for the current stage. The
OpenAI Agents SDK runs the agent loop; its wiring in agent_runner.py is
imported only for a run. This module holds the run state behind the tools,
checks that every check was assessed and that the action is allowed, and
returns the audit and the action in the formats of the pipeline.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from lib.batch_audit.checklist import Checklist, ChecklistCheck
from lib.batch_audit.schema import AUDIT_SCHEMA_VERSION, validate_audit_document
from lib.datasets.data_room import DataRoom
from lib.infrastructure.ai_text_generation import Review
from lib.infrastructure.ai_text_generation.json import validate_json_schema
from lib.infrastructure.logging import get_logger

logger = get_logger(__name__)

# Skill name in the audit, the same as in the pipeline's audit.
AUDIT_SKILL = "submission_ready"


@dataclass
class SubmissionReview:
    """State of one agent run: the checklist, the recorded results and the action."""

    # Startup name used in the instructions.
    startup: str
    # Current Dealum stage, for example "Application".
    stage: str
    data_room: DataRoom
    checklist: Checklist
    # Result schema of one check.
    audit_schema: dict[str, Any]
    # Response schema with only the actions allowed at this stage.
    action_schema: dict[str, Any]
    # Business review of an action that matches the schema.
    review_action: Callable[[dict[str, Any]], Review[dict[str, Any]]]
    # Recorded result per check number.
    results: dict[str, dict[str, Any]] = field(default_factory=dict)
    action: dict[str, Any] | None = None
    tool_calls: Counter = field(default_factory=Counter)

    def expected_checks(self) -> dict[str, ChecklistCheck]:
        return {
            check.number: check
            for chapter in self.checklist.chapters
            for check in chapter.checks
        }

    def missing_checks(self) -> list[str]:
        return [number for number in self.expected_checks() if number not in self.results]

    def get_checklist(self) -> str:
        lines = [f"# {self.checklist.title}"]
        for chapter in self.checklist.chapters:
            lines.append(f"\n## {chapter.number} {chapter.title}")
            for check in chapter.checks:
                recorded = " (recorded)" if check.number in self.results else ""
                lines.append(f"\n### {check.number} {check.name}{recorded}\n\n{check.description}")
        return "\n".join(lines)

    def record_check(self, number: str, result_json: str) -> str:
        expected = self.expected_checks()
        number = number.strip()
        if number not in expected:
            return f"Unknown check number {number!r}. Use the numbers from get_checklist."
        try:
            result = json.loads(result_json)
        except json.JSONDecodeError as error:
            return f"The result is not valid JSON: {error}. Record check {number} again."
        try:
            validate_json_schema(result, self.audit_schema, label=f"Result of check {number}")
        except ValueError as error:
            return f"{error}. Record check {number} again."
        self.results[number] = result
        return f"Recorded check {number}. {len(self.missing_checks())} checks are still open."

    def recorded_checks(self) -> str:
        if not self.results:
            return "No checks recorded yet."
        lines = ["| No | Check | Status | Rationale |", "|---|---|---|---|"]
        for number, check in self.expected_checks().items():
            result = self.results.get(number)
            if result is None:
                lines.append(f"| {number} | {check.name} | not recorded | |")
                continue
            rationale = " ".join(str(result.get("rationale", "")).split())
            lines.append(f"| {number} | {check.name} | {result.get('status')} | {rationale} |")
        return "\n".join(lines)

    def submit_proposed_action(self, action_json: str) -> str:
        missing = self.missing_checks()
        if missing:
            return f"Record all checks first; {len(missing)} checks are still open."
        try:
            action = json.loads(action_json)
        except json.JSONDecodeError as error:
            return f"The action is not valid JSON: {error}. Submit it again."
        try:
            validate_json_schema(action, self.action_schema, label="Proposed action")
        except ValueError as error:
            return f"{error}. Submit the action again."
        review = self.review_action(action)
        if not review.accepted:
            return f"{' '.join(review.problems)} Submit the action again."
        self.action = review.output
        return "Proposed action saved."

    def audit_document(self, model: str) -> dict[str, Any]:
        """Return the recorded results in the batch_audit envelope."""
        document = {
            "schema_version": AUDIT_SCHEMA_VERSION,
            "skill": AUDIT_SKILL,
            "checklist_title": self.checklist.title,
            "dataset": self.data_room.startup_slug,
            "model": model,
            "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "response_schema": self.audit_schema,
            "chapters": [
                {
                    "number": chapter.number,
                    "title": chapter.title,
                    "checks": [
                        {
                            "number": check.number,
                            "check": check.name,
                            "result": self.results[check.number],
                            "error": None,
                        }
                        for check in chapter.checks
                    ],
                }
                for chapter in self.checklist.chapters
            ],
        }
        return validate_audit_document(document, require_complete=True)


def follow_up_message(review: SubmissionReview) -> str | None:
    """Return the message that asks the agent to finish, or None when it is complete."""
    missing = review.missing_checks()
    if missing:
        return (
            f"These checks are not recorded yet: {', '.join(missing)}. Assess and "
            "record them, then submit the proposed action."
        )
    if review.action is None:
        return "All checks are recorded. Submit the proposed action with submit_proposed_action."
    return None


async def run_screening(review: SubmissionReview, config: dict[str, Any]) -> None:
    """Run the agent and check that it recorded every check and an action.

    Raises:
        RuntimeError: The agent did not finish, even after one follow-up.
    """
    # Imported only for a run, so tests can replace the SDK wiring.
    from skills.submission_ready.agent_runner import run_review

    startup_slug = review.data_room.startup_slug
    started = time.monotonic()
    usage, follow_up = await run_review(review, config)
    runtime_seconds = round(time.monotonic() - started, 1)
    missing = review.missing_checks()
    if missing or review.action is None:
        raise RuntimeError(
            f"[{startup_slug}] The screening agent did not finish: {len(missing)} "
            f"checks not recorded ({', '.join(missing)}), proposed action "
            f"{'submitted' if review.action else 'missing'}; it used "
            f"{usage.total_tokens} tokens in {runtime_seconds} s."
        )
    logger.info(
        "[%s] Screening agent finished in %s s with %s tokens; read %d of %d documents; "
        "follow-up needed: %s; tool calls: %s",
        startup_slug, runtime_seconds, usage.total_tokens, len(review.data_room.documents_read),
        len(review.data_room.parsed_paths), follow_up, dict(review.tool_calls),
    )
