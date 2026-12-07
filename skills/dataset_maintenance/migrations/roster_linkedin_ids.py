"""Version 1: normalize roster ID cells without changing other table content."""
from __future__ import annotations

import unicodedata
from pathlib import Path, PurePosixPath

from lib.datasets.paths import dataset_location, list_all_dataset_names
from lib.insights.locking import atomic_write
from lib.markdown_tables import CELL_SPLIT_RE, is_separator_row, split_cells
from lib.people.discovery import _manual_header_key, _markdown_cell_text, _parse_manual_persons_table
from lib.people.linkedin.identity import extract_linkedin_id
from lib.people.markdown import _markdown_link_target


def _normalize_cells(content: str) -> tuple[str, list[dict], list[dict]]:
    """Use shared table/ID parsing, retaining original line endings and padding."""
    lines = content.splitlines(keepends=True)
    column = None
    changes, warnings = [], []
    for number, line in enumerate(lines, 1):
        if not line.strip().startswith("|") or not line.strip().endswith("|"):
            column = None
            continue
        cells = split_cells(line)
        headers = [_manual_header_key(_markdown_cell_text(cell)) for cell in cells]
        if "full-name" in headers and "linkedin-id" in headers:
            column = headers.index("linkedin-id")
            continue
        if column is None or is_separator_row(line):
            continue
        if column >= len(cells):
            raise ValueError(f"Roster row {number} has no LinkedIn-ID cell")
        raw = _markdown_cell_text(cells[column])
        if not raw:
            continue
        canonical = extract_linkedin_id(_markdown_link_target(raw))
        if not canonical or "%" in canonical:
            warnings.append({"line": number, "id": raw, "reason": "ID cannot be normalized safely; preserved for review"})
            continue
        if any(c not in "-_" and unicodedata.category(c)[0] not in "LMN" for c in canonical):
            warnings.append({"line": number, "id": raw, "reason": "Suspicious decoded ID retained; identity review required"})
        if canonical == raw:
            continue
        pieces = CELL_SPLIT_RE.split(line)
        original = pieces[column + 1]
        leading = original[:len(original) - len(original.lstrip())]
        trailing = original[len(original.rstrip()):]
        pieces[column + 1] = leading + canonical + trailing
        lines[number - 1] = "|".join(pieces)
        changes.append({"line": number, "old": raw, "new": canonical})
    return "".join(lines), changes, warnings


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
