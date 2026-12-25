"""Submission screening by an agent with tools limited to one application's documents.

The agent reads the selected Dealum application, assesses every check of the
submission checklist and proposes the action for the current stage. The
shared ChecklistReview records and validates the checks and keeps the results
of a manual audit; this module adds the proposed action, which must be
allowed at the stage and pass the business review of the pipeline. The
OpenAI Agents SDK runs the agent loop; its wiring in agent_runner.py is
imported only for a run.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from lib.batch_audit.agent_review import ChecklistReview, run_checklist_review
from lib.infrastructure.ai_text_generation import Review
from lib.infrastructure.ai_text_generation.json import validate_json_schema


@dataclass(kw_only=True)
class SubmissionReview(ChecklistReview):
    """State of one screening run: the checklist, the recorded results and the proposed action."""

    AUDIT_SKILL = "submission_ready"
    FINAL_TOOL = "submit_proposed_action"
    FINAL_NAME = "proposed action"
    ASSESS_HINT = "Assess and record them, then submit the proposed action."

    # Current Dealum stage, for example "Application".
    stage: str
    # Response schema with only the actions allowed at this stage.
    action_schema: dict[str, Any]
    # Business review of an action that matches the schema.
    review_action: Callable[[dict[str, Any]], Review[dict[str, Any]]]
    action: dict[str, Any] | None = None

    def final_submitted(self) -> bool:
        return self.action is not None

    def withdraw_final(self) -> None:
        self.action = None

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


async def run_screening(review: SubmissionReview, config: dict[str, Any]) -> None:
    """Run the agent and check that it recorded every check and an action.

    Raises:
        RuntimeError: The agent did not finish, even after one follow-up.
    """
    # Imported only for a run, so tests can replace the SDK wiring.
    from skills.submission_ready.agent_runner import run_review

    await run_checklist_review(review, run_review, config, agent_name="screening agent")
