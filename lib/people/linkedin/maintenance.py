"""Inspect and manually reconcile outstanding LinkedIn profiles."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from lib.datasets.paths import dataset_location
from lib.infrastructure.logging import get_logger
from lib.people.linkedin.identity import (
    extract_linkedin_id,
    linkedin_profile_not_found,
    profile_linkedin_id,
    profile_redirect,
    profile_requested_id,
)
from lib.people.linkedin.journal import LinkedInRunJournal
from lib.people.linkedin.registry import (
    KNOWN_STATUSES,
    STATUS_FAILED,
    STATUS_NOT_FOUND,
    STATUS_OPEN,
    LinkedInRegistry,
)
from lib.people.linkedin.acquisition import acquisition_lock
from lib.people.linkedin.store import LinkedInProfileStore
from lib.storage import get_storage

logger = get_logger(__name__)


def retry_profiles(linkedin_ids: list[str], *, registry: LinkedInRegistry | None = None) -> int:
    """Explicitly reset selected failures; never start scraping here.

    Collection failures with a known active run retain that run ID. Completed
    failures receive a fresh submission budget; their old journals remain.
    """
    registry = registry or LinkedInRegistry()
    identities = {extract_linkedin_id(value) for value in linkedin_ids if value.strip()}
    if not identities or "" in identities:
        raise ValueError("Supply at least one LinkedIn profile ID or URL")
    with acquisition_lock(registry):
        def mutate(entries):
            for identity in identities:
                entry = entries.get(identity)
                if entry is None:
                    raise ValueError(f"No registered LinkedIn request: {identity}")
                if entry["status"] != STATUS_FAILED and not (
                    entry["status"] not in KNOWN_STATUSES and entry.get("collection_attempt_count", 0)
                ):
                    raise ValueError(f"LinkedIn request is not a failed acquisition: {identity}")
            for identity in identities:
                entry = entries[identity]
                if entry["status"] == STATUS_FAILED:
                    entry.update(status=STATUS_OPEN, attempt_count=0, next_retry_at=None)
                    entry.pop("submission_id", None)
                    entry.pop("last_run_id", None)
                entry.update(collection_attempt_count=0, next_collection_at=None)
        registry.update(mutate)
    return len(identities)


def diagnose_registry() -> list[dict]:
    diagnostics = []
    storage = get_storage()
    for key, entry in LinkedInRegistry().load().items():
        linkedin_id = entry.get("linkedin_id", "")
        missing_datasets = []
        stored_datasets = []
        for dataset in entry.get("datasets", []):
            try:
                location = dataset_location(dataset)
            except FileNotFoundError:
                missing_datasets.append(dataset)
                continue
            profile_path = f"{location.raw_rel}/linkedin/{linkedin_id}.json"
            if linkedin_id and storage.exists(profile_path):
                stored_datasets.append(dataset)
        diagnostics.append(
            {
                "registry_key": key,
                **entry,
                "missing_datasets": missing_datasets,
                "cached_datasets": stored_datasets,
            }
        )
    return diagnostics


def import_profiles(
    file_path: str,
    dataset: str | None = None,
    *,
    registry: LinkedInRegistry | None = None,
    storage=None,
) -> int:
    """Store manually retrieved profiles and reconcile their registry entries."""
    try:
        payload = json.loads(Path(file_path).read_text(encoding="utf-8"))
    except Exception as error:
        raise RuntimeError(
            f"Failed to read LinkedIn import file {file_path}: {error}"
        ) from error
    profiles = payload if isinstance(payload, list) else [payload]
    registry = registry or LinkedInRegistry()
    storage = storage or get_storage()
    imported = 0

    with acquisition_lock(registry):
        for profile in profiles:
            if not isinstance(profile, dict):
                logger.warning("Skipping imported LinkedIn value that is not an object")
                continue
            linkedin_id = profile_linkedin_id(profile)
            requested_id = profile_requested_id(profile)
            if requested_id == "":
                logger.warning("Skipping imported profile with invalid originalQuery")
                continue
            request_key = requested_id or linkedin_id
            if linkedin_profile_not_found(profile):
                if request_key:
                    registry.mark_status(request_key, STATUS_NOT_FOUND)
                continue
            if profile.get("error"):
                if request_key:
                    registry.mark_status(request_key, STATUS_FAILED)
                continue
            if not linkedin_id:
                logger.warning("Skipping imported LinkedIn profile without an identifier")
                continue

            registered = registry.find(request_key, request_key)
            target_datasets = list(
                registered[1].get("datasets", []) if registered else []
            )
            if dataset:
                target_dataset = dataset_location(dataset).slug
                if target_dataset not in target_datasets:
                    target_datasets.append(target_dataset)
            if not target_datasets:
                logger.warning(
                    "Cannot import LinkedIn profile %s without a target dataset",
                    linkedin_id,
                )
                continue
            for target_dataset in target_datasets:
                location = dataset_location(target_dataset)
                LinkedInProfileStore(
                    storage,
                    f"{location.raw_rel}/linkedin",
                ).write(linkedin_id, profile)
            redirect = profile_redirect(profile)
            if redirect:
                requested, current = redirect
                LinkedInRunJournal(registry.path.parent / "linkedin_runs").publish_aliases(uuid4().hex, {
                    "phase": "reconciled", "source": "manual_import",
                    "verified_aliases": {requested: current},
                })
            registry.remove_identity(request_key)
            imported += 1
    return imported
