"""Hold back the insights of a run until the whole run has succeeded."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lib.insights.file import InsightFile

# Path to the insight and its new content. Tasks started inside the block share it.
_HELD: ContextVar[dict[str, tuple[InsightFile, str]] | None] = ContextVar("held_insights", default=None)


def hold(insight: InsightFile, content: str) -> bool:
    """Keep the content in memory; return False when saves are not held back."""
    held = _HELD.get()
    if held is None:
        return False
    held[insight.path] = (insight, content)
    return True


def held_content(path: str) -> str | None:
    """Return the content that waits to be saved at the path, if there is any."""
    entry = (_HELD.get() or {}).get(path)
    return entry[1] if entry else None


@contextmanager
def save_when_finished(enabled: bool = True) -> Iterator[None]:
    """Save the insights of the block together, after it succeeded.

    Inside the block, `save` writes nothing, and `content` and `exists` already
    show the new version. If the block fails, no stored file has changed.
    Do not run prerequisite skills inside it: their finished results would be
    lost with a failure.
    """
    if not enabled:
        yield
        return
    held: dict[str, tuple[InsightFile, str]] = {}
    token = _HELD.set(held)
    try:
        yield
    finally:
        _HELD.reset(token)
    for insight, content in held.values():
        insight.save(content)
