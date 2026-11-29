"""Durable, local actor diagnostics, separate from rotating application logs."""

from __future__ import annotations

import json
import os
from pathlib import Path


class LinkedInRunJournal:
    """One atomic JSON record per submission or collected legacy run.

    The coordinator serializes writers. Records live next to the existing
    registry in runtime storage, never in a startup's source documents.
    """

    def __init__(self, directory: Path):
        self.directory = directory

    def _path(self, identifier: str) -> Path:
        if not identifier or any(character not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for character in identifier):
            raise ValueError("Invalid LinkedIn run journal identifier")
        return self.directory / f"{identifier}.json"

    def read(self, identifier: str) -> dict:
        path = self._path(identifier)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def write(self, identifier: str, record: dict) -> None:
        path = self._path(identifier)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False, indent=2, default=str)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        # Persist the rename before allowing deletion of the remote evidence.
        descriptor = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
