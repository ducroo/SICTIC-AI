"""OpenAI Agents SDK wiring of the screening agent: the agent, its tools and the run.

agent.py imports this module only for a run, so tests can replace it. The
document tools are the shared ones on the application's DataRoom; the other
tools call the methods of SubmissionReview in agent.py.
"""

import json
from typing import Any

from agents import Agent, RunContextWrapper, function_tool, set_tracing_disabled

from lib.infrastructure.ai_text_generation.agent_model import (
    TokenUsage,
    agent_model,
    agent_model_settings,
)
from lib.infrastructure.ai_text_generation.agent_tools import (
    document_tools,
    fill_placeholders,
    run_with_follow_up,
)
from lib.infrastructure.logging import get_logger
from lib.model_config import llm_endpoint
from skills.submission_ready.agent import SubmissionReview, follow_up_message

logger = get_logger(__name__)


def build_agent(review: SubmissionReview, model: Any, check_config: dict[str, Any]) -> Any:
    """Build the screening agent with tools limited to the application and the review state.

    Args:
        review: The run state that the tools read and change.
        model: The agent's model.
        check_config: The `submission_ready` configuration.
    """
    def call(ctx: RunContextWrapper[SubmissionReview], name: str, *args: Any) -> str:
        """Count the tool call and run it on the review state."""
        ctx.context.tool_calls[name] += 1
        return getattr(ctx.context, name)(*args)

    @function_tool
    def get_checklist(ctx: RunContextWrapper[SubmissionReview]) -> str:
        """Show every check of the submission checklist with its number and description."""
        return call(ctx, "get_checklist")

    @function_tool
    def record_check(ctx: RunContextWrapper[SubmissionReview], number: str, result_json: str) -> str:
        """Record the result of one check.

        Args:
            number: Check number from get_checklist, for example "1.2".
            result_json: The result as a JSON object that matches the result schema.
        """
        return call(ctx, "record_check", number, result_json)

    @function_tool
    def recorded_checks(ctx: RunContextWrapper[SubmissionReview]) -> str:
        """Show all checks with their recorded status and rationale."""
        return call(ctx, "recorded_checks")

    @function_tool
    def submit_proposed_action(ctx: RunContextWrapper[SubmissionReview], action_json: str) -> str:
        """Submit the proposed action, after all checks are recorded.

        Args:
            action_json: The action as a JSON object that matches the action schema.
        """
        return call(ctx, "submit_proposed_action", action_json)

    settings = check_config["settings"]["agent"]
    instructions = fill_placeholders(
        check_config["agent_instructions"],
        startup=review.startup,
        stage=review.stage,
        application_folder=review.data_room.folder,
        policy=check_config["policy"],
        audit_response_schema=json.dumps(review.audit_schema, indent=2),
        response_instructions=check_config["response_instructions"],
        action_schema=json.dumps(review.action_schema, indent=2),
    )
    return Agent[SubmissionReview](
        name="Submission screener",
        instructions=instructions,
        tools=[*document_tools(), get_checklist, record_check, recorded_checks, submit_proposed_action],
        model=model,
        model_settings=agent_model_settings(settings["request_timeout_seconds"]),
    )


async def run_review(review: SubmissionReview, config: dict[str, Any]) -> tuple[TokenUsage, bool]:
    """Run the agent, with one follow-up turn when it did not finish.

    Args:
        review: The run state that the tools read and change.
        config: The `submission_ready` configuration.

    Returns:
        The token usage and whether the follow-up was needed.
    """
    # Keep prompts and documents out of OpenAI's tracing dashboard.
    set_tracing_disabled(True)
    settings = config["settings"]["agent"]
    usage = TokenUsage()
    agent = build_agent(review, agent_model(settings["max_total_tokens"], usage), config)
    startup_slug = review.data_room.startup_slug
    try:
        follow_up = await run_with_follow_up(
            agent, f"Screen the application of {review.startup}.",
            state=review, max_turns=settings["max_turns"],
            follow_up=lambda: follow_up_message(review), label=startup_slug,
        )
        return usage, follow_up
    finally:
        # Logged also when the run fails, because the provider bills these tokens.
        logger.info("[%s] Agent model usage of %s: %s",
                    startup_slug, llm_endpoint().model, vars(usage))
