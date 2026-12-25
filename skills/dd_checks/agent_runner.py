"""OpenAI Agents SDK wiring of the DD agent: the agents, their tools and the run.

agent.py imports this module only for a run, so tests can replace it. The
document and checklist tools are the shared ones on the startup's DataRoom
and the review state; get_checklists and submit_priorities call DdReview in
agent.py.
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
from skills.dd_checks.agent import DdReview
from skills.dd_checks.dd_checks import audit_instructions_with_context


def build_agent(review: DdReview, model: Any, config: dict[str, Any]) -> Any:
    """Build the main agent and its checklist agent with tools scoped to the review."""
    list_documents, read_document, search_text = document_tools()
    get_checklist, record_check, recorded_checks = checklist_tools(DdReview)

    @function_tool
    def get_checklists(ctx: RunContextWrapper[DdReview], product_type: str) -> str:
        """Select the DD checklists for the startup's product type.

        Args:
            product_type: The product type from the classification rules, for example "software".
        """
        return call_tool(ctx, ctx.context, "get_checklists", product_type)

    @function_tool
    def submit_priorities(ctx: RunContextWrapper[DdReview], markdown: str) -> str:
        """Submit the final priorities as Markdown.

        Args:
            markdown: The complete priorities in the required format.
        """
        return call_tool(ctx, ctx.context, "submit_priorities", markdown)

    dd_config = config["dd_checks"]
    settings = dd_config["settings"]["agent"]
    model_settings = agent_model_settings(settings["request_timeout_seconds"])

    def chapter_instructions(ctx: RunContextWrapper[DdReview], _agent: Any) -> str:
        state = ctx.context
        return fill_placeholders(
            dd_config["agent_chapter_instructions"],
            startup=state.startup,
            audit_instructions=audit_instructions_with_context(
                state.dd_config, state.product_type or "general",
            ),
            response_schema=json.dumps(state.response_schema, indent=2),
        )

    checklist_agent = Agent[DdReview](
        name="Checklist assessor",
        instructions=chapter_instructions,
        tools=[list_documents, read_document, search_text, get_checklist, record_check],
        model=model,
        model_settings=model_settings,
    )
    main_instructions = fill_placeholders(
        dd_config["agent_instructions"],
        startup=review.startup,
        industry_type_instructions=dd_config["industry_type_llm_instructions"],
        priorities_instructions=config["dd_priorities"]["llm_instructions"].replace(
            "{{startup}}", review.startup,
        ),
    )
    return Agent[DdReview](
        name="DD reviewer",
        instructions=main_instructions,
        tools=[
            list_documents,
            read_document,
            search_text,
            get_checklists,
            checklist_agent.as_tool(
                tool_name="assess_checklist",
                tool_description=(
                    "Assess and record every check of one checklist. Input: the "
                    "checklist title as returned by get_checklists."
                ),
                max_turns=settings["chapter_max_turns"],
                # Errors stop the run instead of becoming a vague tool message.
                failure_error_function=None,
            ),
            recorded_checks,
            submit_priorities,
        ],
        model=model,
        model_settings=model_settings,
    )


async def run_review(review: DdReview, config: dict[str, Any]) -> tuple[TokenUsage, bool]:
    """Run the agent, with one follow-up turn when it did not finish.

    Returns the token usage and whether the follow-up was needed.
    """
    return await run_agent(
        lambda model: build_agent(review, model, config),
        f"Review the startup {review.startup}.",
        state=review, settings=config["dd_checks"]["settings"]["agent"],
        label=review.data_room.startup_slug,
    )
