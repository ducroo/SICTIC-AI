"""Version 1: normalize roster ID cells without changing other table content."""
from __future__ import annotations

import unicodedata
from pathlib import Path, PurePosixPath

from lib.datasets.paths import dataset_location, list_all_dataset_names
from lib.insights.locking import atomic_write
from lib.people.discovery import _parse_manual_persons_table, rewrite_roster_linkedin_cells
from lib.people.linkedin.identity import extract_linkedin_id
from lib.people.markdown import _markdown_link_target


def _normalize_cells(content: str) -> tuple[str, list[dict], list[dict]]:
    """Use shared table/ID parsing, retaining original line endings and padding."""
    changes, warnings = [], []

    def normalize(raw: str, number: int) -> str | None:
        canonical = extract_linkedin_id(_markdown_link_target(raw))
        if not canonical or "%" in canonical:
            warnings.append({"line": number, "id": raw, "reason": "ID cannot be normalized safely; preserved for review"})
            return None
        if any(c not in "-_" and unicodedata.category(c)[0] not in "LMN" for c in canonical):
            warnings.append({"line": number, "id": raw, "reason": "Suspicious decoded ID retained; identity review required"})
        if canonical != raw:
            changes.append({"line": number, "old": raw, "new": canonical})
        return canonical

    return rewrite_roster_linkedin_cells(content, normalize), changes, warnings


def inventory(storage, **_kwargs) -> dict:
    from . import file_state

    step = {"version": 1, "files": [], "checks": {}, "updates": [],
            "conflicts": [], "warnings": [], "backup_paths": []}
    for dataset in list_all_dataset_names():
        location = dataset_location(dataset)
        for relative, _mtime in sorted(storage.list_with_mtime(location.insights_rel, recursive=True)):
            path = PurePosixPath(relative)
            if path.suffix.lower() != ".md":
                continue
            first = path.parts[0]
            legacy = (first == "persons-in-dataset" or
                      (len(path.parts) == 1 and first.startswith("persons-in-dataset-")))
            current = (first == "persons_in_dataset" or
                       (len(path.parts) == 1 and first.startswith("persons_in_dataset-")))
            if not (legacy or current):
                continue
            full = f"{location.insights_rel}/{relative}"
            step["files"].append(full)
            try:
                step["checks"][full] = file_state(storage, full)
                if legacy:
                    raise ValueError("Run skill_names migration first, then inventory roster_linkedin_ids again")
                content = storage.read_bytes(full).decode("utf-8")
                if _parse_manual_persons_table(content) is None:
                    raise ValueError("Unsupported roster table")
                rewritten, changes, warnings = _normalize_cells(content)
                step["warnings"].extend({"path": full, **warning} for warning in warnings)
                if changes:
                    step["updates"].append({"path": full, "content": rewritten, "changes": changes})
                    step["backup_paths"].append(full)
            except (ValueError, OSError, TypeError, AttributeError) as error:
                step["conflicts"].append({"path": full, "reason": str(error)})
    step["pending"] = len(step["updates"])
    step["summary"] = {"rosters_scanned": len(step["files"]), "rosters_to_update": step["pending"],
                       "id_cells_to_normalize": sum(len(item["changes"]) for item in step["updates"]),
                       "conflicts": len(step["conflicts"]), "warnings": len(step["warnings"])}
    return step


def apply(step, *, storage, record, **_kwargs):
    from . import file_state

    for item in step["updates"]:
        path = item["path"]
        expected = step["checks"][path]
        if file_state(storage, path) != expected:
            raise ValueError(f"Roster changed during migration: {path}")
        atomic_write(Path(storage.local_path(path)), item["content"])
        storage.set_mtime(path, expected["mtime"])
        record({"migration": "roster_linkedin_ids", "path": path, "cells_normalized": len(item["changes"])})
