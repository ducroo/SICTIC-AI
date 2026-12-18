"""Tools and run steps shared by agent workflows with the OpenAI Agents SDK.

The document tools work on any run state that has a `data_room` and counts
its tool calls in `tool_calls`, for example the DD review of dd_checks.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import Any, Protocol

from agents import Agent, RunContextWrapper, Runner, function_tool

from lib.datasets.data_room import DataRoom
from lib.infrastructure.logging import get_logger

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


def document_tools() -> list[Any]:
    """Return the tools list_documents, read_document and search_text on the run state's data room."""

    def call(ctx: RunContextWrapper[DocumentRunState], name: str, *args: Any) -> str:
        """Count the tool call and run it on the data room."""
        ctx.context.tool_calls[name] += 1
        return getattr(ctx.context.data_room, name)(*args)

    @function_tool
    def list_documents(ctx: RunContextWrapper[DocumentRunState]) -> str:
        """List the startup's documents with their pages, length and first words."""
        return call(ctx, "list_documents")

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
        return call(ctx, "read_document", document, first_page, last_page, part)

    @function_tool
    def search_text(ctx: RunContextWrapper[DocumentRunState], pattern: str) -> str:
        """Search all documents for a word, phrase or regular expression, ignoring case.

        It finds the exact text, not its meaning. Join the same term in every
        language of the data room with "|".

        Args:
            pattern: Text or regular expression to find, for example "cap table|shareholder".
        """
        return call(ctx, "search_text", pattern)

    return [list_documents, read_document, search_text]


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
