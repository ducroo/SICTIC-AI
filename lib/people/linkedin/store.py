"""Persistence for raw LinkedIn profile responses."""

from __future__ import annotations

import json

from lib.infrastructure.logging import get_logger
from lib.people.linkedin.cleaning import clean_linkedin_payload
from lib.people.linkedin.identity import extract_linkedin_id, profile_linkedin_id
from lib.slugify import slugify

logger = get_logger(__name__)


class LinkedInProfileStore:
    def __init__(self, storage, profile_path: str):
        self.storage = storage
        self.profile_path = profile_path

    def load_all(self) -> dict[str, dict]:
        if not self.storage.exists(self.profile_path):
            return {}
        profiles = {}
        owners = {}
        for filename in self.storage.list(self.profile_path, suffix=".json"):
            try:
                payload = json.loads(
                    self.storage.read_text(f"{self.profile_path}/{filename}")
                )
            except Exception as error:
                logger.warning(
                    "Ignoring invalid LinkedIn profile file %s: %s",
                    filename,
                    error,
                )
                continue
            if not isinstance(payload, dict):
                logger.warning(
                    "Ignoring LinkedIn profile %s: JSON value is not an object",
                    filename,
                )
                continue
            linkedin_id = profile_linkedin_id(payload)
            if not linkedin_id:
                logger.warning("Ignoring LinkedIn profile %s without an identifier", filename)
                continue
            slug = slugify(linkedin_id)
            if not slug:
                raise ValueError(f"Empty LinkedIn profile filename slug: {linkedin_id!r}")
            if slug in owners and owners[slug] != linkedin_id:
                raise ValueError(f"LinkedIn filename collision: {owners[slug]!r} and {linkedin_id!r}")
            if linkedin_id in profiles and profiles[linkedin_id] != payload:
                raise ValueError(f"Conflicting snapshots for {linkedin_id!r}; migrate existing profiles first")
            owners[slug] = linkedin_id
            profiles[linkedin_id] = payload
        return profiles

    def write(self, linkedin_id: str, payload: dict) -> dict:
        if not linkedin_id:
            raise ValueError("LinkedIn profile writes require a LinkedIn ID")
        payload_id = profile_linkedin_id(payload)
        if payload.get("publicIdentifier") and not payload_id:
            raise ValueError("Invalid publicIdentifier in LinkedIn profile")
        canonical_id = payload_id or extract_linkedin_id(linkedin_id)
        slug = slugify(canonical_id)
        if not slug:
            raise ValueError(f"Empty LinkedIn profile filename slug: {canonical_id!r}")
        filename = f"{slug}.json"
        for existing in self.storage.list(self.profile_path, suffix=".json"):
            filename_matches = slugify(existing.removesuffix(".json")) == slug
            try:
                previous = json.loads(
                    self.storage.read_text(f"{self.profile_path}/{existing}")
                )
            except (ValueError, OSError) as error:
                if filename_matches:
                    raise ValueError(f"Cannot establish LinkedIn filename owner: {existing!r}") from error
                continue
            previous_id = profile_linkedin_id(previous) if isinstance(previous, dict) else ""
            if not filename_matches and (not previous_id or slugify(previous_id) != slug):
                continue
            if previous_id != canonical_id:
                raise ValueError(
                    f"LinkedIn filename collision at {existing!r}: "
                    f"{previous_id!r} and {canonical_id!r}"
                )
            if existing != filename:
                raise ValueError(f"Noncanonical LinkedIn filename {existing!r}; migrate existing profiles first")
        cleaned = clean_linkedin_payload(payload)
        # Retain identity even when shared cleaning removes the source URL.
        cleaned["publicIdentifier"] = canonical_id
        self.storage.mkdir(self.profile_path)
        self.storage.write_text(
            f"{self.profile_path}/{filename}",
            json.dumps(cleaned, indent=2),
        )
        return cleaned
