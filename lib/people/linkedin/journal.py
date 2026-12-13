"""Durable, local actor diagnostics, separate from rotating application logs."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path

from lib.people.linkedin.identity import profile_redirect


class LinkedInRunJournal:
    """One atomic JSON record per submission or collected legacy run.

    The coordinator serializes writers. Records live next to the existing
    registry in runtime storage, never in a startup's source documents.
    """

    def __init__(self, directory: Path):
        self.directory = directory

    @property
    def alias_path(self) -> Path:
        return self.directory.with_name("linkedin_aliases.json")

    def _path(self, identifier: str) -> Path:
        if not identifier or any(character not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for character in identifier):
            raise ValueError("Invalid LinkedIn run journal identifier")
        return self.directory / f"{identifier}.json"

    def read(self, identifier: str) -> dict:
        path = self._path(identifier)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def write(self, identifier: str, record: dict) -> None:
        self._write(self._path(identifier), record)

    def alias_lookup(self) -> dict[str, list[str]]:
        """Read the index, or build it from saved evidence under the acquisition lock."""
        if self.alias_path.exists():
            return json.loads(self.alias_path.read_text(encoding="utf-8"))
        aliases: dict[str, list[str]] = {}
        for path in sorted(self.directory.glob("*.json")):
            self._index_aliases(aliases, json.loads(path.read_text(encoding="utf-8")))
        self._write(self.alias_path, aliases)
        return aliases

    @staticmethod
    def _verified_aliases(record: dict) -> Iterator[tuple[str, str]]:
        if "verified_aliases" in record:
            yield from record["verified_aliases"].items()
        elif record.get("phase") == "reconciled":
            # Legacy journals have canonical IDs and the original provider payloads.
            canonical_ids = record.get("canonical_ids", {})
            for payload in record.get("results", []):
                if not isinstance(payload, dict):
                    continue
                redirect = profile_redirect(payload)
                if redirect and canonical_ids.get(redirect[0]) == redirect[1]:
                    yield redirect

    @classmethod
    def _index_aliases(cls, aliases: dict[str, list[str]], record: dict) -> bool:
        changed = False
        for requested, current in cls._verified_aliases(record):
            targets = aliases.setdefault(requested, [])
            if current not in targets:
                targets.append(current)
                targets.sort()
                changed = True
        return changed

    def publish_aliases(self, identifier: str, record: dict) -> None:
        """Persist the journal evidence and update the derived index under the same lock."""
        self.write(identifier, record)
        aliases = self.alias_lookup()
        if self._index_aliases(aliases, record):
            self._write(self.alias_path, aliases)

    @staticmethod
    def _write(path: Path, record: dict) -> None:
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


def resolve_linkedin_id(linkedin_id: str, aliases: dict[str, list[str]]) -> str:
    """Follow verified redirects, preserving the input on conflicts or cycles."""
    current = linkedin_id
    visited = set()
    while targets := aliases.get(current):
        if len(targets) != 1 or current in visited:
            return linkedin_id
        visited.add(current)
        current = targets[0]
    return current
