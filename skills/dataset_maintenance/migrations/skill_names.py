"""Version 1: rename only known insight skill components; preserve identities."""
from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath

from lib.datasets.paths import dataset_location_for_domain, iter_domains, storage_domain_config
from lib.infrastructure.configuration import get_env_var
from lib.insights.locking import atomic_write
from lib.insights.manifest import MANIFEST_VERSION
from lib.insights.paths import MANIFEST_FILENAME


def skill_aliases() -> dict[str, str]:
    """Actual skill packages plus shared insight producers without a skill folder."""
    packages = Path(get_env_var("REPO_PATH")) / "skills"
    names = {p.name for p in packages.iterdir() if (p / "SKILL.md").is_file()}
    names.update({"batch_audit", "structured_output", "job_criteria"})
    return {name.replace("_", "-"): name for name in sorted(names) if "_" in name}


def _skill_prefix(filename: str, aliases: dict[str, str]) -> str:
    for old in sorted(aliases, key=len, reverse=True):
        if filename.startswith(old + "-"):
            return aliases[old] + filename[len(old):]
    return filename


def _rename(relative: str, aliases: dict[str, str]) -> str:
    path = PurePosixPath(relative)
    if len(path.parts) > 1:
        parts = [aliases.get(path.parts[0], path.parts[0]), *path.parts[1:]]
        # batch_audit explicitly builds <calling-skill>-<checklist>-<model>.
        # Only that producer embeds skill names in its filename identity.
        if parts[0] == "batch_audit":
            parts[-1] = _skill_prefix(parts[-1], aliases)
        return str(PurePosixPath(*parts))
    filename = _skill_prefix(relative, aliases)
    prefix = "batch_audit-"
    if filename.startswith(prefix):
        filename = prefix + _skill_prefix(filename[len(prefix):], aliases)
    return filename


def inventory(storage, **_kwargs) -> dict:
    from . import file_state

    aliases = skill_aliases()
    step = {"version": 1, "aliases": aliases, "checks": {}, "files": [],
            "renames": [], "manifests": [], "conflicts": [], "warnings": [],
            "backup_paths": [], "manifest_locks": [], "old_directories": []}
    destinations = {}
    roots = []
    for domain in iter_domains():
        config = storage_domain_config()["domains"][domain]
        for name in storage.list(config["dataset_root"]):
            if not storage.is_dir(f"{config['dataset_root']}/{name}"):
                continue
            location = dataset_location_for_domain(name, domain)
            if storage.is_dir(location.raw_rel):
                roots.append(location)
            else:
                step["warnings"].append({"dataset": name, "reason": "Not a discoverable dataset"})
    for location in roots:
        root = location.insights_rel
        try:
            local_root = Path(storage.local_path(root))
            for path in [local_root, *local_root.rglob("*")]:
                if path.is_symlink():
                    raise ValueError(f"Migration does not follow symlinks: {path}")
            for relative, _mtime in sorted(storage.list_with_mtime(root, recursive=True)):
                if relative.endswith(".lock"):
                    continue
                source = f"{root}/{relative}"
                state = file_state(storage, source)
                step["checks"][source] = state
                step["files"].append(source)
                target = f"{root}/{_rename(relative, aliases)}"
                if target == source:
                    continue
                step["checks"][target] = file_state(storage, target)
                previous = destinations.setdefault(target, source)
                existing = step["checks"][target]
                if previous != source or (existing and existing["sha256"] != state["sha256"]):
                    step["conflicts"].append({"reason": "Different files claim the same target",
                                              "paths": [source, target, previous]})
                    continue
                step["renames"].append({"source": source, "target": target,
                                         "deduplicate": existing is not None})
                if len(PurePosixPath(relative).parts) > 1 and PurePosixPath(relative).parts[0] in aliases:
                    step["old_directories"].append(f"{root}/{PurePosixPath(relative).parts[0]}")

            # Freshness metadata lives in routed parsed storage, not the insight folder.
            parsed_parent = str(PurePosixPath(location.parsed_rel).parent)
            manifest_path = f"{parsed_parent}/insights/{MANIFEST_FILENAME}"
            state = file_state(storage, manifest_path)
            step["checks"][manifest_path] = state
            if state is None:
                continue
            manifest = json.loads(storage.read_text(manifest_path))
            if manifest.get("version") != MANIFEST_VERSION or not isinstance(manifest.get("entries"), dict):
                raise ValueError(f"Unsupported insight manifest: {manifest_path}")
            entries = {}
            for path, entry in manifest["entries"].items():
                target = (f"{root}/{_rename(path[len(root)+1:], aliases)}"
                          if path.startswith(root + "/") else path)
                if target in entries and entries[target] != entry:
                    step["conflicts"].append({"reason": "Conflicting freshness entries", "paths": [path, target]})
                entries[target] = entry
            if entries != manifest["entries"]:
                step["manifest_locks"].append(manifest_path)
                step["manifests"].append({"path": manifest_path, "content": {**manifest, "entries": entries}})
        except (ValueError, OSError, TypeError, AttributeError) as error:
            step["conflicts"].append({"reason": str(error), "dataset": location.slug})
    step["old_directories"] = sorted(set(step["old_directories"]))
    step["backup_paths"] = sorted({item["source"] for item in step["renames"]}
                                  | {item["path"] for item in step["manifests"]})
    step["pending"] = len(step["renames"]) + len(step["manifests"])
    step["summary"] = {"datasets_scanned": len(roots), "files_scanned": len(step["files"]),
                       "renames": sum(not r["deduplicate"] for r in step["renames"]),
                       "identical_duplicates": sum(r["deduplicate"] for r in step["renames"]),
                       "manifests": len(step["manifests"]), "conflicts": len(step["conflicts"]),
                       "warnings": len(step["warnings"])}
    return step


def apply(step, *, storage, record, **_kwargs):
    from . import file_state

    for item in step["renames"]:
        source, target = item["source"], item["target"]
        if file_state(storage, source) != step["checks"][source] or file_state(storage, target) != step["checks"][target]:
            raise ValueError(f"File changed during migration: {source}")
        destination = Path(storage.local_path(target))
        destination.parent.mkdir(parents=True, exist_ok=True)
        if item["deduplicate"]:
            storage.remove(source)
        else:
            os.rename(storage.local_path(source), destination)
        record({"migration": "skill_names", **item})
    for item in step["manifests"]:
        if file_state(storage, item["path"]) != step["checks"][item["path"]]:
            raise ValueError(f"Manifest changed during migration: {item['path']}")
        atomic_write(Path(storage.local_path(item["path"])),
                     json.dumps(item["content"], indent=2, sort_keys=True) + "\n")
        record({"migration": "skill_names", "manifest": item["path"]})
    for directory in step["old_directories"]:
        root = Path(storage.local_path(directory))
        if root.is_dir():
            for child in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                if child.is_dir() and not any(child.iterdir()):
                    child.rmdir()
            if not any(root.iterdir()):
                root.rmdir()
