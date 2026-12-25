"""OpenAI Agents SDK wiring of the screening agent: the agent, its tools and the run.

agent.py imports this module only for a run, so tests can replace it. The
document and checklist tools are the shared ones on the application's
DataRoom and the review state; submit_proposed_action calls SubmissionReview
in agent.py.
"""

import json
from typing import Any

from agents import Agent, RunContextWrapper, function_tool

from lib.infrastructure.ai_text_generation.agent_model import TokenUsage, agent_model_settings
from lib.infrastructure.ai_text_generation.agent_tools import (
    call_tool,
    checklist_tools,
    document_tools,
    fill_placeholders,
    run_agent,
)
from skills.submission_ready.agent import SubmissionReview


def build_agent(review: SubmissionReview, model: Any, check_config: dict[str, Any]) -> Any:
    """Build the screening agent with tools limited to the application and the review state.

    Args:
        review: The run state that the tools read and change.
        model: The agent's model.
        check_config: The `submission_ready` configuration.
    """

    @function_tool
    def submit_proposed_action(ctx: RunContextWrapper[SubmissionReview], action_json: str) -> str:
        """Submit the proposed action, after all checks are recorded.

        Args:
            action_json: The action as a JSON object that matches the action schema.
        """
        return call_tool(ctx, ctx.context, "submit_proposed_action", action_json)

    settings = check_config["settings"]["agent"]
    instructions = fill_placeholders(
        check_config["agent_instructions"],
        startup=review.startup,
        stage=review.stage,
        application_folder=review.data_room.folder,
        policy=check_config["policy"],
        audit_response_schema=json.dumps(review.response_schema, indent=2),
        response_instructions=check_config["response_instructions"],
        action_schema=json.dumps(review.action_schema, indent=2),
    )
    return Agent[SubmissionReview](
        name="Submission screener",
        instructions=instructions,
        tools=[*document_tools(), *checklist_tools(SubmissionReview), submit_proposed_action],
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
    return await run_agent(
        lambda model: build_agent(review, model, config),
        f"Screen the application of {review.startup}.",
        state=review, settings=config["settings"]["agent"], label=review.data_room.startup_slug,
    )
