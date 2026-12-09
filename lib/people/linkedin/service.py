"""LinkedIn profile retrieval and outstanding-profile workflow."""

from __future__ import annotations

from collections.abc import Callable

from rapidfuzz import fuzz

from lib.datasets.paths import dataset_location, dataset_raw_path
from lib.infrastructure.apify import ApifyAdapter
from lib.infrastructure.errors import InfrastructureError, InfrastructureErrorKind
from lib.infrastructure.logging import get_logger
from lib.people.linkedin.identity import (
    extract_linkedin_id,
    profile_full_name,
    profile_linkedin_id,
    sanitize_name,
)
from lib.people.linkedin.acquisition import (
    LINKEDIN_PROFILE_ACTOR, LinkedInAcquisitionCoordinator, acquisition_lock,
)
from lib.people.linkedin.journal import LinkedInRunJournal, resolve_linkedin_id
from lib.people.linkedin.registry import (
    STATUS_FAILED,
    STATUS_NOT_FOUND,
    LinkedInRegistry,
)
from lib.people.linkedin.store import LinkedInProfileStore
from lib.people.model import Person, extract_email_addresses
from lib.storage import get_storage

logger = get_logger(__name__)


def find_cached_person(
    person: Person,
    cached: list[Person],
    *,
    fuzzy_threshold: int = 90,
) -> Person | None:
    """Resolve a stored profile without crossing an explicit identity boundary."""
    if person.linkedin_id:
        return next(
            (
                candidate
                for candidate in cached
                if candidate.linkedin_id == person.linkedin_id
            ),
            None,
        )
    if person.email_addresses:
        requested = set(person.email_addresses)
        matches = [
            candidate
            for candidate in cached
            if requested & set(candidate.email_addresses)
        ]
        if len(matches) == 1:
            return matches[0]
    requested_name = sanitize_name(person.full_name)
    if not requested_name:
        return None
    scored = [
        (
            fuzz.token_sort_ratio(
                requested_name.casefold(),
                sanitize_name(candidate.full_name).casefold(),
            ),
            candidate,
        )
        for candidate in cached
        if candidate.full_name
    ]
    if not scored:
        return None
    score, candidate = max(scored, key=lambda item: item[0])
    return candidate if score >= fuzzy_threshold else None


def _person_from_payload(linkedin_id: str, payload: dict) -> Person:
    return Person(
        full_name=profile_full_name(payload),
        linkedin_id=linkedin_id,
        email_addresses=extract_email_addresses(payload),
        linkedin_profile=payload,
    )


class LinkedInResolver:
    """Retrieve LinkedIn profiles and maintain their outstanding-profile state."""

    def __init__(
        self,
        dataset_name: str,
        *,
        storage=None,
        registry: LinkedInRegistry | None = None,
        apify_factory: Callable[[], ApifyAdapter] = ApifyAdapter,
        wait_seconds: int = 60,
    ):
        location = dataset_location(dataset_name)
        self.dataset_name = location.slug
        self.storage = storage or get_storage()
        self.profile_store = LinkedInProfileStore(
            self.storage,
            f"{dataset_raw_path(self.dataset_name)}/linkedin",
        )
        self.registry = registry or LinkedInRegistry()
        self._journal = LinkedInRunJournal(self.registry.path.parent / "linkedin_runs")
        self._aliases: dict[str, list[str]] | None = None
        self._apify_factory = apify_factory
        self.wait_seconds = wait_seconds
        self.profiles = self.profile_store.load_all()

    def _refresh_aliases(self) -> None:
        if self._journal.alias_path.exists():
            self._aliases = self._journal.alias_lookup()
        else:
            with acquisition_lock(self.registry):
                self._aliases = self._journal.alias_lookup()

    def resolve_linkedin_id(self, linkedin_id: str) -> str:
        """Return the current handle for a verified alias, or the supplied handle."""
        if self._aliases is None:
            self._refresh_aliases()
        return resolve_linkedin_id(linkedin_id, self._aliases)

    def _resolve_person_id(self, person: Person) -> None:
        current = self.resolve_linkedin_id(person.linkedin_id)
        if current != person.linkedin_id:
            person.linkedin_id = current
            if person.linkedin_profile and profile_linkedin_id(person.linkedin_profile) != current:
                person.linkedin_profile = {}

    def get_cached_persons(self) -> list[Person]:
        return [
            _person_from_payload(linkedin_id, payload)
            for linkedin_id, payload in self.profiles.items()
        ]

    def get_all_persons(self) -> list[str]:
        return sorted(
            person.display_name
            for person in self.get_cached_persons()
            if person.display_name
        )

    def _store_profile(self, payload: dict, datasets: list[str]) -> str | None:
        linkedin_id = self._payload_linkedin_id(payload)
        if not linkedin_id:
            return None
        stored_profile = payload
        for dataset in datasets:
            stored_profile = LinkedInProfileStore(
                self.storage,
                f"{dataset_raw_path(dataset)}/linkedin",
            ).write(linkedin_id, payload)
        if self.dataset_name in datasets:
            self.profiles[linkedin_id] = stored_profile
        return linkedin_id

    @staticmethod
    def _payload_linkedin_id(payload: dict) -> str:
        return profile_linkedin_id(payload)

    def resolve_pending_profiles(self) -> None:
        """Resume this dataset's registered requests through one resolver pass.

        Collect finished runs, submit open requests and propagate unresolved
        statuses before the caller checks its reusable insight.
        """
        pending = [
            Person(full_name=entry.get("full_name", ""), linkedin_id=entry["linkedin_id"])
            for entry in self.registry.load().values()
            if self.dataset_name in entry.get("datasets", [])
            and entry.get("linkedin_id")
            and entry.get("status") != STATUS_NOT_FOUND
        ]
        self.get_profiles(pending)

    def collect_pending_profiles(self) -> list[Person]:
        """Collect existing runs; return this dataset's unresolved requests.

        Does not submit open requests or wait for running actors. Callers can
        honor manual artifacts before passing the returned people to get_profiles.
        Run IDs and failed statuses remain owned by the shared registry.
        """
        self._process_outstanding_profiles(submit_open=False)
        self.profiles.update(self.profile_store.load_all())
        self._refresh_aliases()
        pending = {}
        for entry in self.registry.load().values():
            if self.dataset_name not in entry.get("datasets", []) or entry.get("status") == STATUS_NOT_FOUND:
                continue
            linkedin_id = self.resolve_linkedin_id(entry["linkedin_id"])
            if linkedin_id not in self.profiles:
                pending[linkedin_id] = Person(full_name=entry.get("full_name", ""), linkedin_id=linkedin_id)
        return list(pending.values())

    def _process_outstanding_profiles(self, *, submit_open: bool = True) -> None:
        LinkedInAcquisitionCoordinator(
            self.registry, dataset_name=self.dataset_name,
            store_profile=self._store_profile, apify_factory=self._apify_factory,
            wait_seconds=self.wait_seconds,
        ).process(submit_open=submit_open)

    def _register_profiles(self, persons: list[Person]) -> set[str]:
        requested_ids: set[str] = set()
        with acquisition_lock(self.registry):
            # Another dataset job may have completed while this caller waited.
            self.profiles.update(self.profile_store.load_all())
            self._aliases = self._journal.alias_lookup()
            for person in persons:
                self._resolve_person_id(person)
                linkedin_id = extract_linkedin_id(person.linkedin_id)
                if not linkedin_id:
                    continue
                requested_ids.add(linkedin_id)
                if linkedin_id in self.profiles:
                    self.registry.remove_identity(linkedin_id)
                    continue
                self.registry.upsert(
                    linkedin_id, dataset=self.dataset_name,
                    full_name=person.full_name, linkedin_id=linkedin_id,
                )
        return requested_ids

    def _raise_for_unresolved(self, requested_ids: set[str]) -> None:
        entries = self.registry.load()
        failed = []
        pending = []
        for linkedin_id in requested_ids:
            entry = entries.get(linkedin_id)
            if not entry:
                continue
            status = entry.get("status")
            if status == STATUS_NOT_FOUND:
                continue
            if status == STATUS_FAILED and entry.get("next_retry_at") is None:
                failed.append(linkedin_id)
            elif entry.get("collection_attempt_count", 0) and entry.get("next_collection_at") is None:
                failed.append(linkedin_id)
            elif status != STATUS_NOT_FOUND:
                pending.append(linkedin_id)
        if failed:
            raise InfrastructureError(
                "LinkedIn profiles require manual retrieval: "
                + ", ".join(sorted(failed)),
                kind=InfrastructureErrorKind.SERVICE_UNAVAILABLE,
                provider="linkedin",
                operation="get_profiles",
                recoverable=True,
            )
        if pending:
            raise InfrastructureError(
                "LinkedIn profiles are still being processed: "
                + ", ".join(sorted(pending)),
                kind=InfrastructureErrorKind.RESOURCE_BUSY,
                provider="linkedin",
                operation="get_profiles",
            )

    def get_profiles(
        self,
        person_list: list[Person],
        allow_scrape: bool = True,
    ) -> list[Person]:
        """Return the supplied people enriched with available LinkedIn profiles."""
        self._refresh_aliases()
        cached = self.get_cached_persons()
        outstanding: list[Person] = []
        for person in person_list:
            self._resolve_person_id(person)
            cleaned_name = sanitize_name(person.full_name)
            if cleaned_name:
                person.full_name = cleaned_name
            match = find_cached_person(person, cached)
            if match is not None:
                person.merge(match)
            elif person.linkedin_id:
                outstanding.append(person)

        if not outstanding:
            return person_list
        requested_ids = self._register_profiles(outstanding)
        if not allow_scrape:
            return person_list

        self._process_outstanding_profiles()
        self.profiles.update(self.profile_store.load_all())
        self._refresh_aliases()
        current_ids = {self.resolve_linkedin_id(linkedin_id) for linkedin_id in requested_ids}
        resolved = [
            _person_from_payload(linkedin_id, self.profiles[linkedin_id])
            for linkedin_id in current_ids if linkedin_id in self.profiles
        ]
        for person in person_list:
            self._resolve_person_id(person)
            match = find_cached_person(person, resolved)
            if match is not None:
                person.merge(match)
        self._raise_for_unresolved(current_ids - self.profiles.keys())
        return person_list
