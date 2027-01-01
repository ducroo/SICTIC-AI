"""Hold back the insights of a run until the whole run has succeeded."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

from lib.insights.manifest import drop_insight_entries
from lib.insights.selection import ranked_models
from lib.storage import get_storage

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
    If the process stops while the files are written, the ones it did not reach
    are no longer reusable in the version of any ranked model, so the next run
    generates them again instead of returning an older version of another model.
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
    if _HELD.get() is None:
        _forget_freshness([insight for insight, _content in held.values()])
    for insight, content in held.values():
        insight.save(content)


def _forget_freshness(insights: list[InsightFile]) -> None:
    paths: dict[str, set[str]] = {}
    models = [model for model, _slug in ranked_models()]
    for insight in insights:
        versions = {insight.path} | {insight._candidate(model).path for model in models}
        paths.setdefault(insight._manifest_path, set()).update(versions)
    for manifest_path, insight_paths in paths.items():
        drop_insight_entries(get_storage(), manifest_path, insight_paths)
