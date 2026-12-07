"""Plan and apply local LinkedIn filename migration without retrieving profiles."""

from __future__ import annotations

import hashlib
import json
import os
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from uuid import uuid4

from lib.datasets.paths import dataset_location_for_domain, storage_domain_config
from lib.insights.locking import atomic_write
from lib.insights.naming import insight_model_slug, strip_model_tag
from lib.people.discovery import rewrite_roster_linkedin_cells
from lib.people.linkedin.acquisition import acquisition_lock
from lib.people.linkedin.identity import extract_linkedin_id, linkedin_profile_not_found, profile_linkedin_id
from lib.people.linkedin.registry import LinkedInRegistry
from lib.people.markdown import _markdown_link_target
from lib.slugify import slugify
from lib.storage import get_storage


PLAN_VERSION = 2


def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _profile_paths(storage) -> dict[str, float]:
    return {
        f"storage/{name}": mtime
        for name, mtime in storage.list_with_mtime("storage", recursive=True)
        if PurePosixPath(name).suffix.lower() == ".json"
        and "linkedin" in PurePosixPath(name).parts[:-1]
    }


def _check_path(storage, path: str) -> None:
    parts = PurePosixPath(path).parts
    if not parts or parts[0] != "storage" or ".." in parts:
        raise ValueError(f"Migration path is outside storage/: {path!r}")
    root = Path(storage.local_path("storage")).resolve()
    candidate = root.joinpath(*parts[1:])
    if not candidate.resolve().is_relative_to(root):
        raise ValueError(f"Migration path escapes storage/: {path!r}")
    for parent in [candidate, *candidate.parents]:
        if parent == root:
            break
        if parent.is_symlink():
            raise ValueError(f"Migration does not follow symlinks: {path!r}")


def _same_file(storage, first: str, second: str) -> bool:
    return storage.exists(first) and storage.exists(second) and Path(
        storage.local_path(first)
    ).samefile(storage.local_path(second))


def _contexts(storage) -> list:
    locations = []
    for domain, config in storage_domain_config()["domains"].items():
        for name in storage.list(config["dataset_root"]):
            location = dataset_location_for_domain(name, domain)
            if storage.is_dir(location.raw_rel):
                locations.append(location)
    return sorted(locations, key=lambda item: len(item.raw_rel), reverse=True)


def _insight_matches(relative: str, old_stem: str) -> bool:
    filename = PurePosixPath(relative).name
    if insight_model_slug(filename) is None:
        return False
    identity = unicodedata.normalize("NFC", strip_model_tag(filename))
    # Subfolder files are <identifier>-<model>; root files have a skill prefix.
    return identity == old_stem or (
        len(PurePosixPath(relative).parts) == 1 and identity.endswith(f"-{old_stem}")
    )


def _manual_roster_path(relative: str) -> bool:
    path = PurePosixPath(relative)
    if not path.name.endswith("-manual.md"):
        return False
    skills = ("persons_in_dataset", "persons-in-dataset")
    if len(path.parts) == 1:
        return path.name.startswith(tuple(f"{skill}-" for skill in skills))
    return path.parts[0] in skills


def _roster_changes(content: str, profiles: list[dict]) -> list[dict]:
    """Prefer an exact identity, falling back to an unambiguous old filename."""
    by_id = defaultdict(dict)
    by_stem = defaultdict(dict)
    for profile in profiles:
        identity, path = profile["id"], profile["path"]
        stem = unicodedata.normalize("NFC", PurePosixPath(path).stem.lower())
        for matches in (by_id[identity], by_stem[stem]):
            if identity not in matches or profile["has_public_identifier"]:
                matches[identity] = profile

    changes = []

    def resolve(raw: str, line: int) -> str | None:
        identity = extract_linkedin_id(_markdown_link_target(raw))
        matches = by_id.get(identity) or by_stem.get(identity, {})
        if len(matches) != 1:
            return None
        profile = next(iter(matches.values()))
        canonical = profile["id"]
        if not profile["has_public_identifier"] or canonical == raw:
            return None
        if "|" in canonical or extract_linkedin_id(canonical) != canonical:
            return None
        changes.append({"line": line, "old": raw, "new": canonical, "profile": profile["path"]})
        return canonical

    rewrite_roster_linkedin_cells(content, resolve)
    return changes


def build_migration_plan(*, storage=None) -> dict:
    """Read-only preview. Source bytes and canonical identities are preserved."""
    storage = storage or get_storage()
    profile_paths = _profile_paths(storage)
    plan = {
        "version": PLAN_VERSION,
        "storage_root": str(Path(storage.local_path("storage")).resolve()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "profile_inventory": sorted(profile_paths),
        "checks": {}, "writes": [], "removals": [], "conflicts": [],
        "skipped": [], "manual_insights": [], "roster_updates": [], "datasets_to_sync": [],
    }

    def remember(path: str, content: bytes | None = None):
        _check_path(storage, path)
        if path not in plan["checks"]:
            plan["checks"][path] = (
                {"sha256": _sha(content if content is not None else storage.read_bytes(path)),
                 "mtime": storage.mtime(path)}
                if storage.exists(path) else None
            )

    locations = _contexts(storage)
    groups = defaultdict(list)
    dossier_profiles = defaultdict(list)
    for path in sorted(profile_paths):
        try:
            _check_path(storage, path)
            content = storage.read_bytes(path)
            remember(path, content)
            payload = json.loads(content)
            if not isinstance(payload, dict) or payload.get("error") or linkedin_profile_not_found(payload):
                raise ValueError("Not a successful individual profile object")
            identity = profile_linkedin_id(payload)
            if not identity:
                raise ValueError("No profile identifier or profile URL")
            try:
                slug = slugify(identity)
            except ValueError as error:
                plan["conflicts"].append({"reason": str(error), "paths": [path]})
                continue
            if not slug:
                plan["conflicts"].append({"reason": "Empty filename slug", "paths": [path]})
                continue
            target = str(PurePosixPath(path).with_name(f"{slug}.json"))
            record = {
                "path": path, "id": identity, "mtime": profile_paths[path],
                "has_public_identifier": bool(payload.get("publicIdentifier")),
                "semantic_hash": _sha(json.dumps(payload, sort_keys=True).encode()),
            }
            groups[target].append(record)
            location = next((loc for loc in locations if path.startswith(f"{loc.raw_rel}/linkedin/")), None)
            if location is not None:
                dossier_profiles[location.insights_rel].append(record)
        except (ValueError, OSError, TypeError, AttributeError) as error:
            plan["skipped"].append({"path": path, "reason": str(error)})

    source_lists, insight_lists = {}, {}
    writes, removals, manual = {}, {}, {}
    related_owners = {}

    def remove(path: str, reason: str, replacement: str | None = None):
        remember(path)
        removals[path] = {"path": path, "reason": reason, "replacement": replacement}

    for target, records in sorted(groups.items()):
        identities = {record["id"] for record in records}
        if len(identities) != 1:
            plan["conflicts"].append({
                "reason": "Different publicIdentifiers share one filename slug",
                "paths": [record["path"] for record in records],
                "identifiers": sorted(identities), "target": target,
            })
            continue
        changes = [record for record in records if record["path"] != target]
        if not changes:
            continue
        remember(target)
        if storage.exists(target) and target not in {r["path"] for r in records} and not any(
            _same_file(storage, target, r["path"]) for r in records
        ):
            plan["conflicts"].append({"reason": "Target is not a usable matching profile", "paths": [target]})
            continue
        newest = max(record["mtime"] for record in records)
        finalists = [record for record in records if record["mtime"] == newest]
        if len({record["semantic_hash"] for record in finalists}) != 1:
            plan["conflicts"].append({
                "reason": "Different snapshots have equal newest modification times",
                "paths": [record["path"] for record in finalists],
            })
            continue
        winner = min(finalists, key=lambda record: (record["path"] != target, record["path"]))
        if winner["path"] != target:
            writes[target] = {"source": winner["path"], "target": target, "kind": "profile"}
        for record in changes:
            source = record["path"]
            remove(source, "profile filename/duplicate", target)
            location = next((loc for loc in locations if source.startswith(f"{loc.raw_rel}/")), None)
            if location is None:
                continue  # Temporary caches have no associated dataset artifacts.
            plan["datasets_to_sync"].append(location.slug)
            if location.raw_rel not in source_lists:
                source_lists[location.raw_rel] = storage.list_with_mtime(location.raw_rel, recursive=True)
                insight_lists[location.insights_rel] = storage.list_with_mtime(location.insights_rel, recursive=True)
            old_stem = unicodedata.normalize("NFC", PurePosixPath(source).stem)
            new_stem = PurePosixPath(target).stem
            for relative, _ in source_lists[location.raw_rel]:
                related = f"{location.raw_rel}/{relative}"
                name = PurePosixPath(relative)
                if related in profile_paths or unicodedata.normalize("NFC", name.stem) != old_stem:
                    continue
                destination = str(PurePosixPath(related).with_name(f"{new_stem}{name.suffix}"))
                if related == destination:
                    continue
                remember(related)
                remember(destination)
                previous = related_owners.setdefault(related, destination)
                if previous != destination:
                    plan["conflicts"].append({"reason": "Related file has multiple target names", "paths": [related]})
                    continue
                if storage.exists(destination) and not _same_file(storage, related, destination):
                    if plan["checks"][related]["sha256"] != plan["checks"][destination]["sha256"]:
                        plan["conflicts"].append({"reason": "Related target contains different content", "paths": [related, destination]})
                        continue
                else:
                    if destination in writes and writes[destination]["source"] != related:
                        plan["conflicts"].append({"reason": "Multiple files claim related destination", "paths": [related, destination]})
                        continue
                    writes[destination] = {"source": related, "target": destination, "kind": "related"}
                remove(related, "related source filename", destination)
            for relative, _ in insight_lists[location.insights_rel]:
                if not _insight_matches(relative, old_stem):
                    continue
                insight = f"{location.insights_rel}/{relative}"
                remember(insight)
                if insight_model_slug(PurePosixPath(relative).name) == "manual":
                    manual[insight] = {"path": insight, "old_stem": old_stem, "new_stem": new_stem}
                else:
                    remove(insight, "generated insight with old filename identifier")

    for root, profiles in sorted(dossier_profiles.items()):
        insights = insight_lists.get(root)
        if insights is None:
            insights = storage.list_with_mtime(root, recursive=True)
        for relative, _ in sorted(insights):
            if not _manual_roster_path(relative):
                continue
            path = f"{root}/{relative}"
            try:
                _check_path(storage, path)
                content = storage.read_bytes(path)
                remember(path, content)
                changes = _roster_changes(content.decode("utf-8"), profiles)
            except (ValueError, OSError) as error:
                plan["conflicts"].append({"reason": str(error), "paths": [path]})
                continue
            if changes:
                plan["roster_updates"].append({"path": path, "changes": changes})

    plan["writes"] = sorted(writes.values(), key=lambda item: item["target"])
    plan["removals"] = sorted(removals.values(), key=lambda item: item["path"])
    plan["manual_insights"] = sorted(manual.values(), key=lambda item: item["path"])
    plan["datasets_to_sync"] = sorted(set(plan["datasets_to_sync"]))
    plan["summary"] = {
        "profiles_scanned": len(profile_paths),
        "profile_writes": sum(item["kind"] == "profile" for item in plan["writes"]),
        "profile_old_files": sum(item["reason"] == "profile filename/duplicate" for item in plan["removals"]),
        "related_renames": sum(item["reason"] == "related source filename" for item in plan["removals"]),
        "generated_insights_removed": sum(item["replacement"] is None for item in plan["removals"]),
        "manual_insights_preserved": len(manual),
        "manual_rosters_updated": len(plan["roster_updates"]),
        "roster_linkedin_ids_updated": sum(len(item["changes"]) for item in plan["roster_updates"]),
        "conflicts": len(plan["conflicts"]), "skipped": len(plan["skipped"]),
    }
    return plan


def apply_migration_plan(plan: dict, *, storage=None, archive_storage=None, registry=None) -> dict:
    """Apply an unchanged preview under the existing acquisition lock, with backups."""
    storage = storage or get_storage()
    archive_storage = archive_storage or get_storage()
    if plan.get("version") != PLAN_VERSION or plan.get("conflicts"):
        raise ValueError("Cannot apply an unsupported plan or a plan with conflicts")
    registry = registry or LinkedInRegistry()
    with acquisition_lock(registry):
        fresh = build_migration_plan(storage=storage)
        compared = ("storage_root", "profile_inventory", "checks", "writes", "removals",
                    "manual_insights", "roster_updates", "conflicts", "skipped", "datasets_to_sync")
        if any(fresh.get(key) != plan.get(key) for key in compared):
            raise ValueError("Migration plan is stale or changed; generate and review a new preview")
        touched = {item["path"] for item in plan["removals"]}
        touched.update(item["source"] for item in plan["writes"])
        touched.update(item["target"] for item in plan["writes"])
        touched.update(item["path"] for item in plan["roster_updates"])
        archive = f"cache/linkedin_profile_migration/runs/{uuid4().hex}"
        if Path(archive_storage.local_path(archive)).resolve().is_relative_to(
            Path(storage.local_path("storage")).resolve()
        ):
            raise ValueError("Migration backups must remain outside active storage/")
        result = {"phase": "backing_up", "archive": str(archive_storage.local_path(archive)),
                  "backups": {}, "completed": []}

        def journal():
            atomic_write(Path(archive_storage.local_path(f"{archive}/result.json")),
                         json.dumps(result, indent=2) + "\n")

        atomic_write(Path(archive_storage.local_path(f"{archive}/plan.json")),
                     json.dumps(plan, indent=2) + "\n")
        journal()
        for path in sorted(touched):
            expected = plan["checks"][path]
            if expected is None:
                continue
            try:
                content = storage.read_bytes(path)
                if _sha(content) != expected["sha256"] or storage.mtime(path) != expected["mtime"]:
                    raise ValueError(f"File changed during migration backup: {path}")
                backup = f"{archive}/backup/{path}"
                archive_storage.write_bytes(backup, content)
                archive_storage.set_mtime(backup, expected["mtime"])
                result["backups"][path] = backup
            except Exception as error:
                result.update(phase="failed", error=str(error))
                journal()
                raise
        result["phase"] = "applying"
        journal()
        try:
            for item in plan["writes"]:
                source, target = item["source"], item["target"]
                content = archive_storage.read_bytes(result["backups"][source])
                temporary = f"{target}.migration-{uuid4().hex}.tmp"
                holding = None
                old_spelling = next((removal["path"] for removal in plan["removals"]
                    if removal["replacement"] == target
                    and _same_file(storage, removal["path"], target)), None)
                try:
                    storage.write_bytes(temporary, content)
                    storage.set_mtime(temporary, plan["checks"][source]["mtime"])
                    # APFS can preserve the old directory-entry case when replacing
                    # a case-insensitive alias. Free that spelling before installing.
                    if old_spelling:
                        holding = f"{target}.case-{uuid4().hex}.tmp"
                        os.replace(storage.local_path(target), storage.local_path(holding))
                    try:
                        os.replace(storage.local_path(temporary), storage.local_path(target))
                    except Exception:
                        if holding:
                            os.replace(storage.local_path(holding), storage.local_path(old_spelling))
                        raise
                finally:
                    storage.remove(temporary)
                    if holding:
                        storage.remove(holding)
                if storage.read_bytes(target) != content:
                    raise ValueError(f"Migration write verification failed: {target}")
                result["completed"].append({"write": target})
                journal()
            for item in plan["roster_updates"]:
                path = item["path"]
                _check_path(storage, path)
                original = archive_storage.read_bytes(result["backups"][path])
                expected = plan["checks"][path]
                if storage.read_bytes(path) != original or storage.mtime(path) != expected["mtime"]:
                    raise ValueError(f"Roster changed during migration: {path}")
                replacements = {change["line"]: change["new"] for change in item["changes"]}
                updated = rewrite_roster_linkedin_cells(
                    original.decode("utf-8"), lambda _raw, line: replacements.get(line),
                )
                atomic_write(Path(storage.local_path(path)), updated)
                storage.set_mtime(path, expected["mtime"])
                if storage.read_bytes(path) != updated.encode("utf-8"):
                    raise ValueError(f"Roster write verification failed: {path}")
                result["completed"].append({"roster": path, "ids_updated": len(replacements)})
                journal()
            for item in plan["removals"]:
                path, replacement = item["path"], item["replacement"]
                # Case-only renames on a case-insensitive filesystem refer to one inode.
                if not replacement or not _same_file(storage, path, replacement):
                    storage.remove(path)
                result["completed"].append({"remove": path})
                journal()
            result["phase"] = "complete"
        except Exception as error:
            result.update(phase="failed", error=str(error))
            journal()
            raise
        journal()
        return result
