"""Versioned, inventory-first operational migrations.

Each handler owns its inventory and application; this module owns saved-plan
validation, backups and the run journal. See references/migrations.md.
"""
from __future__ import annotations

import hashlib
import json
import os
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from lib.insights.locking import atomic_write, manifest_write_lock
from lib.model_config import embedding_model
from lib.storage import get_storage
from . import qdrant_layout, roster_linkedin_ids, skill_names

MIGRATIONS = {"skill_names": skill_names, "qdrant_layout": qdrant_layout,
              "roster_linkedin_ids": roster_linkedin_ids}
PLAN_VERSION = 1


def file_state(storage, path: str) -> dict | None:
    """Fingerprint a file, rejecting symlinks in its routed storage tree."""
    # Storage validates relative paths; resolving also detects parent symlinks.
    if path.split("/", 1)[0] not in {"storage", "docling_data", "cache"}:
        raise ValueError(f"Migration path is outside managed storage: {path}")
    local = Path(storage.local_path(path))
    root = Path(storage.local_path(path.split("/", 1)[0]))
    for parent in [local, *local.parents]:
        if parent.is_symlink():
            raise ValueError(f"Migration does not follow symlinks: {path}")
        if parent == root:
            break
    if not local.exists():
        return None
    return {"sha256": hashlib.sha256(local.read_bytes()).hexdigest(),
            "mtime": local.stat().st_mtime}


def build_migration_plan(only: list[str] | None = None, *, embeddings: str | None = None,
                         storage=None, admin=None) -> dict:
    """Inventory selected migrations without instantiating a dataset adapter."""
    storage = storage or get_storage()
    selected = sorted(set(only if only is not None else MIGRATIONS))
    if not selected or set(selected) - MIGRATIONS.keys():
        raise ValueError(f"Select migrations from: {', '.join(MIGRATIONS)}")
    model = embeddings or embedding_model()
    steps = {}
    for name in selected:
        steps[name] = MIGRATIONS[name].inventory(storage, embeddings=model, admin=admin)
    return {
        "version": PLAN_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "roots": {name: str(Path(storage.local_path(name)).resolve())
                  for name in ("storage", "docling_data", "cache")},
        "embeddings": model, "selected": selected, "migrations": steps,
        "conflicts": [{"migration": name, **conflict}
                      for name, step in steps.items() for conflict in step["conflicts"]],
        "summary": {name: step["summary"] for name, step in steps.items()},
    }


def apply_migration_plan(plan: dict, *, storage=None, admin=None) -> dict:
    """Re-inventory, back up all affected files, then apply the exact saved plan."""
    storage = storage or get_storage()
    if plan.get("version") != PLAN_VERSION or plan.get("conflicts"):
        raise ValueError("Cannot apply an unsupported plan or a plan with conflicts")
    lock = Path(storage.local_path("cache/dataset_migrations/migration"))
    with ExitStack() as stack:
        stack.enter_context(manifest_write_lock(lock))
        fresh = build_migration_plan(plan["selected"], embeddings=plan["embeddings"],
                                     storage=storage, admin=admin)
        # Participate in the existing insight-manifest lock, not a replacement.
        manifest_paths = sorted({p for step in fresh["migrations"].values()
                                 for p in step.get("manifest_locks", [])})
        for path in manifest_paths:
            stack.enter_context(manifest_write_lock(Path(storage.local_path(path))))
        if manifest_paths:
            fresh = build_migration_plan(plan["selected"], embeddings=plan["embeddings"],
                                         storage=storage, admin=admin)
        if {k: v for k, v in fresh.items() if k != "created_at"} != {
            k: v for k, v in plan.items() if k != "created_at"
        }:
            raise ValueError("Migration plan is stale or changed; generate a new inventory")
        archive = f"cache/dataset_migrations/runs/{uuid4().hex}"
        if Path(storage.local_path(archive)).resolve().is_relative_to(
            Path(storage.local_path("storage")).resolve()
        ):
            raise ValueError("Migration backups must remain outside active storage/")
        result = {"phase": "backing_up", "archive": str(storage.local_path(archive)),
                  "backups": {}, "completed": []}

        def journal():
            atomic_write(Path(storage.local_path(f"{archive}/result.json")),
                         json.dumps(result, indent=2) + "\n")

        def record(item):
            result["completed"].append(item)
            # Append durable events rather than rewriting an ever-growing journal
            # for each of thousands of file moves. Summary snapshots mark phases.
            with Path(storage.local_path(f"{archive}/progress.jsonl")).open("a", encoding="utf-8") as events:
                events.write(json.dumps(item) + "\n")
                events.flush()
                os.fsync(events.fileno())

        atomic_write(Path(storage.local_path(f"{archive}/plan.json")),
                     json.dumps(plan, indent=2) + "\n")
        journal()
        try:
            for step in plan["migrations"].values():
                for path in step["backup_paths"]:
                    expected = step["checks"][path]
                    if expected is None or path in result["backups"]:
                        continue
                    if file_state(storage, path) != expected:
                        raise ValueError(f"File changed before backup: {path}")
                    backup = f"{archive}/backup/{path}"
                    storage.write_bytes(backup, storage.read_bytes(path))
                    storage.set_mtime(backup, expected["mtime"])
                    if file_state(storage, backup) != expected:
                        raise ValueError(f"Backup verification failed: {path}")
                    result["backups"][path] = backup
            result["phase"] = "applying"
            journal()
            for name in plan["selected"]:
                MIGRATIONS[name].apply(plan["migrations"][name], storage=storage,
                                       admin=admin, record=record)
            result["phase"] = "verifying"
            journal()
            verified = build_migration_plan(plan["selected"], embeddings=plan["embeddings"],
                                            storage=storage, admin=admin)
            result["verification"] = verified["summary"]
            if verified["conflicts"] or any(step["pending"] for step in verified["migrations"].values()):
                raise ValueError("Post-migration inventory has conflicts or pending actions; inspect the journal")
            result["phase"] = "complete"
        except Exception as error:
            result.update(phase="failed", error=str(error))
            journal()
            raise
        journal()
        return result
