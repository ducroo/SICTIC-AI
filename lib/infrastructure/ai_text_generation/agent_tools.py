"""Tools and run steps shared by agent workflows with the OpenAI Agents SDK.

The document tools work on any run state that has a `data_room` and counts
its tool calls in `tool_calls`. The checklist tools work on a
ChecklistReview from `lib.batch_audit.agent_review`, the agent form of
batch_audit. The agents in dd_checks and submission_ready use both.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import Any, Protocol

from agents import Agent, RunContextWrapper, Runner, function_tool, set_tracing_disabled

from lib.batch_audit.agent_review import ChecklistReview
from lib.datasets.data_room import DataRoom
from lib.infrastructure.ai_text_generation.agent_model import TokenUsage, agent_model
from lib.infrastructure.logging import get_logger
from lib.model_config import llm_endpoint

logger = get_logger(__name__)


class DocumentRunState(Protocol):
    """Run state of an agent that reads a startup's documents."""

    data_room: DataRoom
    # Number of calls per tool name, for the log.
    tool_calls: Counter


def fill_placeholders(template: str, **values: str) -> str:
    """Replace each {{name}} in the template with its value."""
    for name, value in values.items():
        template = template.replace("{{" + name + "}}", value)
    return template


def call_tool(ctx: RunContextWrapper[Any], target: Any, name: str, *args: Any) -> str:
    """Count the tool call in the run state and run the method of that name on the target."""
    ctx.context.tool_calls[name] += 1
    return getattr(target, name)(*args)


def document_tools() -> list[Any]:
    """Return the tools list_documents, read_document and search_text on the run state's data room."""

    @function_tool
    def list_documents(ctx: RunContextWrapper[DocumentRunState]) -> str:
        """List the startup's documents with their pages, length and first words."""
        return call_tool(ctx, ctx.context.data_room, "list_documents")

    @function_tool
    def read_document(
        ctx: RunContextWrapper[DocumentRunState],
        document: str,
        first_page: int | None,
        last_page: int | None,
        part: int | None,
    ) -> str:
        """Read a document, or a range of its pages.

        A page, or a document without page numbers, that is longer than the
        reading limit is read in parts. The result says how to continue.

        Args:
            document: Document path exactly as shown by list_documents.
            first_page: First page to read, or null to start at the beginning.
            last_page: Last page to read, or null to read to the end.
            part: Part of the first page to start with, or null to start with its first part.
        """
        return call_tool(ctx, ctx.context.data_room, "read_document", document, first_page, last_page, part)

    @function_tool
    def search_text(ctx: RunContextWrapper[DocumentRunState], pattern: str) -> str:
        """Search all documents for a word, phrase or regular expression, ignoring case.

        It finds the exact text, not its meaning. Join the same term in every
        language of the data room with "|".

        Args:
            pattern: Text or regular expression to find, for example "cap table|shareholder".
        """
        return call_tool(ctx, ctx.context.data_room, "search_text", pattern)

    return [list_documents, read_document, search_text]


def checklist_tools(review_type: type[ChecklistReview]) -> list[Any]:
    """Return the tools get_checklist, record_check and recorded_checks on the run state.

    Args:
        review_type: The skill's ChecklistReview class. Its TITLED_CHECKLISTS
            decides whether get_checklist takes a title, and its
            SUMMARY_FIELDS what recorded_checks shows.
    """

    @function_tool(name_override="get_checklist")
    def get_titled_checklist(ctx: RunContextWrapper[ChecklistReview], title: str) -> str:
        """Show every check of one checklist with its number and description.

        Args:
            title: The checklist's title.
        """
        return call_tool(ctx, ctx.context, "get_checklist", title)

    @function_tool(name_override="get_checklist")
    def get_the_checklist(ctx: RunContextWrapper[ChecklistReview]) -> str:
        """Show every check of the checklist with its number and description."""
        return call_tool(ctx, ctx.context, "get_checklist")

    @function_tool
    def record_check(ctx: RunContextWrapper[ChecklistReview], number: str, result_json: str) -> str:
        """Record the result of one check.

        Args:
            number: Check number from get_checklist, for example "1.2".
            result_json: The result as a JSON object that matches the result schema.
        """
        return call_tool(ctx, ctx.context, "record_check", number, result_json)

    fields = ["status", *(name.replace("_", " ") for name in review_type.SUMMARY_FIELDS), "rationale"]

    @function_tool(
        description_override=(
            f"Show all checks with their recorded {', '.join(fields[:-1])} and {fields[-1]}."
        ),
    )
    def recorded_checks(ctx: RunContextWrapper[ChecklistReview]) -> str:
        return call_tool(ctx, ctx.context, "recorded_checks")

    get_checklist = get_titled_checklist if review_type.TITLED_CHECKLISTS else get_the_checklist
    return [get_checklist, record_check, recorded_checks]


async def run_with_follow_up(
    agent: Agent[Any],
    prompt: str,
    *,
    state: Any,
    max_turns: int,
    follow_up: Callable[[], str | None],
    label: str,
) -> bool:
    """Run the agent, and once more when it did not finish.

    Args:
        agent: The agent to run.
        prompt: The first user message.
        state: The run state that the tools read and change.
        max_turns: Most turns of each run.
        follow_up: Returns the message that asks the agent to finish, or
            None when the run state is complete.
        label: Name of the run in the log, for example the startup slug.

    Returns:
        Whether the follow-up was needed.
    """
    result = await Runner.run(agent, prompt, context=state, max_turns=max_turns)
    message = follow_up()
    if message is None:
        return False
    logger.info("[%s] Agent did not finish; asking once more: %s", label, message)
    await Runner.run(
        agent, [*result.to_input_list(), {"role": "user", "content": message}],
        context=state, max_turns=max_turns,
    )
    return True


async def run_agent(
    build_agent: Callable[[Any], Agent[Any]],
    prompt: str,
    *,
    state: Any,
    settings: dict[str, Any],
    label: str,
) -> tuple[TokenUsage, bool]:
    """Run an agent within the run's token limit, with one follow-up when it did not finish.

    SDK tracing is disabled, so prompts and documents stay out of the
    provider's tracing dashboard. The token usage is logged also when the run
    fails, because the provider bills those tokens.

    Args:
        build_agent: Builds the agent for the model it gets.
        prompt: The first user message.
        state: The run state; its follow_up_message() returns the message
            that asks the agent to finish, or None when it is complete.
        settings: The agent settings, with `max_total_tokens` and `max_turns`.
        label: Name of the run in the log, for example the startup slug.

    Returns:
        The token usage and whether the follow-up was needed.
    """
    set_tracing_disabled(True)
    usage = TokenUsage()
    agent = build_agent(agent_model(settings["max_total_tokens"], usage))
    try:
        follow_up = await run_with_follow_up(
            agent, prompt, state=state, max_turns=settings["max_turns"],
            follow_up=state.follow_up_message, label=label,
        )
        return usage, follow_up
    finally:
        logger.info("[%s] Agent model usage of %s: %s", label, llm_endpoint().model, vars(usage))
