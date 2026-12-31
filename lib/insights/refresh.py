"""Protect stored insights when a forced refresh cannot finish."""
from __future__ import annotations

from collections.abc import Callable

from lib.insights.file import InsightFile


def keep_better_version(
    insight: InsightFile,
    problem: str,
    *,
    is_better: Callable[[str], bool] = lambda stored: True,
) -> None:
    """Stop a forced refresh whose incomplete result would replace or hide a better one.

    It checks the file that the caller would overwrite first, and then those of
    the other ranked models. Without a better version it returns, and the caller
    saves its incomplete result as in a normal run.

    Args:
        insight: The insight that the caller is about to save.
        problem: What went wrong in this run.
        is_better: Whether the stored content is better than the new result.
            By default every stored version is.

    Raises:
        RuntimeError: A better version is stored. It is unchanged.
    """
    for stored in insight.stored_versions():
        if is_better(stored.content()):
            raise RuntimeError(f"The forced refresh could not finish: {problem}. The stored {stored.path} was kept.")
