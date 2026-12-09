"""Coordinate the shared LinkedIn queue across dataset jobs and processes."""

from __future__ import annotations

import fcntl
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from uuid import uuid4

from lib.infrastructure.configuration import load_repository_config
from lib.infrastructure.errors import InfrastructureError, InfrastructureErrorKind as Kind
from lib.infrastructure.logging import get_logger
from lib.people.linkedin.identity import (
    linkedin_profile_not_found, profile_full_name, profile_linkedin_id, profile_redirect, profile_requested_id,
)
from lib.people.linkedin.journal import LinkedInRunJournal, resolve_linkedin_id
from lib.people.linkedin.registry import KNOWN_STATUSES, STATUS_FAILED, STATUS_NOT_FOUND, STATUS_OPEN

logger = get_logger(__name__)
LINKEDIN_PROFILE_ACTOR = "harvestapi/linkedin-profile-scraper"
LINKEDIN_PROFILE_MODE = "Profile details no email ($4 per 1k)"
_THREAD_LOCK = threading.Lock()
_TERMINAL = {"SUCCEEDED", "FAILED", "TIMED-OUT", "ABORTED"}
_TRANSIENT = {Kind.RATE_LIMIT, Kind.TIMEOUT, Kind.SERVICE_UNAVAILABLE, Kind.RESOURCE_BUSY}


@contextmanager
def acquisition_lock(registry):
    """Separate from the short registry-write lock; all acquisition callers share it."""
    path = registry.path.with_suffix(".acquisition.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with _THREAD_LOCK, path.open("a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _error(error: Exception, *, default: Kind = Kind.INVALID_RESPONSE) -> dict:
    kind = error.kind if isinstance(error, InfrastructureError) else default
    return {"kind": str(kind), "message": str(error), "retryable": kind in _TRANSIENT}


def _result_error(payload: dict) -> dict:
    """Only explicit provider status codes establish a transient profile failure."""
    code = str(payload.get("statusCode") or payload.get("status_code") or "")
    kind = {"401": Kind.AUTHENTICATION, "402": Kind.PERMISSION_DENIED,
            "403": Kind.PERMISSION_DENIED, "408": Kind.TIMEOUT,
            "429": Kind.RATE_LIMIT}.get(code, Kind.INVALID_RESPONSE)
    if code in {"500", "502", "503", "504"}:
        kind = Kind.SERVICE_UNAVAILABLE
    return _error(InfrastructureError(
        str(payload.get("error") or payload.get("message") or "No usable profile returned"),
        kind=kind, provider="linkedin", operation="collect",
    ))


def _usable_profile(payload: dict) -> bool:
    code = str(payload.get("statusCode") or payload.get("status_code") or "")
    return not payload.get("error") and not (code.isdigit() and int(code) >= 400) and bool(
        profile_full_name(payload) or any(payload.get(key) for key in (
            "headline", "about", "experiences", "experience", "education",
        ))
    )


def _requested_identity(payload: dict, entries: dict) -> str:
    requested = profile_requested_id(payload)
    identity = profile_linkedin_id(payload) if requested is None else requested
    return identity if identity in entries else ""


class LinkedInAcquisitionCoordinator:
    """Stateless coordinator; the lock, registry and journal carry shared state.

    Network submission/collection and registry reconciliation are serialized.
    Waiting for an actor happens outside the lock. A caller always reloads the
    queue after waiting, so it cannot collect a run already consumed by a peer.
    """

    def __init__(self, registry, *, dataset_name: str, store_profile: Callable,
                 apify_factory: Callable, wait_seconds: int = 60,
                 journal: LinkedInRunJournal | None = None, settings: dict | None = None,
                 clock: Callable[[], float] = time.time):
        self.registry = registry
        self.dataset_name = dataset_name
        self.store_profile = store_profile
        self.apify_factory = apify_factory
        self.wait_seconds = wait_seconds
        self.journal = journal or LinkedInRunJournal(registry.path.parent / "linkedin_runs")
        self.settings = settings if settings is not None else load_repository_config("linkedin", "acquisition")
        self.clock = clock
        if self.settings["max_attempts"] < 1 or len(self.settings["retry_delays_seconds"]) < self.settings["max_attempts"] - 1:
            raise ValueError("LinkedIn retry settings must provide a delay between each attempt")

    def _retry_at(self, error: dict, attempts: int) -> float | None:
        if not error["retryable"] or attempts >= self.settings["max_attempts"]:
            return None
        return self.clock() + self.settings["retry_delays_seconds"][max(0, attempts - 1)]

    def _fail(self, identities: list[str], error: dict, *, run_id: str | None = None) -> None:
        def mutate(entries):
            for identity in identities:
                entry = entries.get(identity)
                if entry is None or run_id is not None and entry["status"] != run_id:
                    continue
                attempts = max(1, entry.get("attempt_count", 1))
                entry.update(status=STATUS_FAILED, attempt_count=attempts, last_error_kind=error["kind"],
                             last_error=error["message"],
                             next_retry_at=self._retry_at(error, attempts))
        self.registry.update(mutate)

    def _recover_submissions(self) -> None:
        """Recover an accepted run, or block an interrupted/ambiguous submission.

        Never blindly repeat a POST whose acceptance we could not persist.
        """
        def mutate(entries):
            for entry in entries.values():
                identifier = entry.get("submission_id")
                if entry["status"] != STATUS_OPEN or not identifier:
                    continue
                record = self.journal.read(identifier)
                if record.get("run_id"):
                    entry.update(status=record["run_id"], last_run_id=record["run_id"])
                else:
                    entry.update(status=STATUS_FAILED, next_retry_at=None,
                                 last_error_kind=str(Kind.INVALID_RESPONSE),
                                 last_error="Submission interrupted; check Apify before explicitly retrying")
        self.registry.update(mutate)

    def _eligible(self, entry: dict) -> bool:
        return entry["status"] == STATUS_OPEN or (
            entry["status"] == STATUS_FAILED
            and entry.get("next_retry_at") is not None
            and entry["next_retry_at"] <= self.clock()
            and entry.get("attempt_count", 0) < self.settings["max_attempts"]
        )

    def _runs(self, entries: dict, submit_open: bool) -> set[str]:
        return {
            entry["status"] for entry in entries.values()
            if entry["status"] not in KNOWN_STATUSES
            and (submit_open or self.dataset_name in entry.get("datasets", []))
            and self._can_collect(entry)
        }

    def _can_collect(self, entry: dict) -> bool:
        return not entry.get("collection_attempt_count", 0) or (
            entry.get("next_collection_at") is not None
            and entry["next_collection_at"] <= self.clock()
        )

    def _submit(self, apify, identities: list[str]) -> str | None:
        identifier = uuid4().hex
        run_input = {
            "urls": [f"https://www.linkedin.com/in/{identity}/" for identity in identities],
            "profileScraperMode": LINKEDIN_PROFILE_MODE,
        }
        entries = self.registry.load()
        record = {"phase": "submitting", "actor": LINKEDIN_PROFILE_ACTOR,
                  "requested_profiles": identities, "input": run_input,
                  "requests": {identity: entries[identity] for identity in identities},
                  "started_at": self.clock()}
        self.journal.write(identifier, record)

        def start_attempt(current):
            for identity in identities:
                current[identity].update(
                    status=STATUS_OPEN,
                    submission_id=identifier, attempt_count=current[identity].get("attempt_count", 0) + 1,
                    last_attempt_at=self.clock(), next_retry_at=None,
                )
        self.registry.update(start_attempt)
        logger.info("Submitting LinkedIn batch for %d profiles", len(identities))
        try:
            run_id = apify.start_actor(actor_id=LINKEDIN_PROFILE_ACTOR, run_input=run_input)
        except (InfrastructureError, RuntimeError) as exception:
            error = _error(exception)
            # A transport failure on POST can mean the paid job was accepted.
            # Only a definite capacity/rate-limit rejection is safe to resubmit.
            error["retryable"] = error["kind"] in {Kind.RATE_LIMIT, Kind.RESOURCE_BUSY}
            record.update(phase="submission_failed", error=error, finished_at=self.clock())
            self.journal.write(identifier, record)
            self._fail(identities, error)
            logger.warning("LinkedIn submission failed (%s): %s", error["kind"], error["message"])
            return None
        record.update(phase="submitted", run_id=run_id)
        self.journal.write(identifier, record)

        def attach(current):
            for identity in identities:
                if current[identity].get("submission_id") == identifier:
                    current[identity].update(status=run_id, last_run_id=run_id,
                                             collection_attempt_count=0, next_collection_at=None)
        self.registry.update(attach)
        return run_id

    def process(self, *, submit_open: bool = True) -> None:
        apify = None
        new_run = None
        with acquisition_lock(self.registry):
            self._recover_submissions()
            entries = self.registry.load()
            aliases = self.journal.alias_lookup() if submit_open and entries else {}
            identities = sorted(
                key for key, entry in entries.items()
                if submit_open and self._eligible(entry) and resolve_linkedin_id(key, aliases) == key
            )
            runs = self._runs(entries, submit_open)
            if not identities and not runs:
                return
            try:
                apify = self.apify_factory()
            except (InfrastructureError, RuntimeError) as exception:
                error = _error(exception, default=Kind.CONFIGURATION)
                identifier = uuid4().hex
                self.journal.write(identifier, {"phase": "initialization_failed", "error": error,
                                               "requested_profiles": identities, "finished_at": self.clock()})
                def initialize_attempt(current):
                    for identity in identities:
                        current[identity]["attempt_count"] = current[identity].get("attempt_count", 0) + 1
                        current[identity]["last_attempt_at"] = self.clock()
                self.registry.update(initialize_attempt)
                self._fail(identities, error)
                for run_id in runs:
                    first = next(entry for entry in entries.values() if entry["status"] == run_id)
                    journal_id = first.get("submission_id", run_id)
                    record = self.journal.read(journal_id)
                    record.update(run_id=run_id, journal_id=journal_id)
                    self._collection_error(run_id, record, InfrastructureError(
                        error["message"], kind=Kind(error["kind"]), provider="apify", operation="initialize",
                    ))
                logger.warning("Could not initialize LinkedIn acquisition: %s", exception)
                return
            if identities:
                new_run = self._submit(apify, identities)

        if new_run:
            try:
                apify.wait_for_run(new_run, self.wait_seconds)
            except (InfrastructureError, RuntimeError) as error:
                # Keep the run ID: a timeout while waiting is not a failed scrape.
                logger.warning("Could not wait for Apify run %s: %s", new_run, error)

        with acquisition_lock(self.registry):
            entries = self.registry.load()
            for run_id in sorted(self._runs(entries, submit_open)):
                self._collect(apify, run_id)

    def _collection_error(self, run_id: str, record: dict, exception: Exception) -> None:
        error = _error(exception)
        record.update(collection_error=error, last_collection_at=self.clock())
        self.journal.write(record.get("journal_id", run_id), record)
        def mutate(entries):
            for entry in entries.values():
                if entry["status"] != run_id:
                    continue
                attempts = entry.get("collection_attempt_count", 0) + 1
                entry.update(collection_attempt_count=attempts,
                             next_collection_at=self._retry_at(error, attempts),
                             last_error_kind=error["kind"], last_error=error["message"])
        self.registry.update(mutate)
        logger.warning("Could not collect Apify run %s (%s): %s", run_id, error["kind"], exception)

    def _collect(self, apify, run_id: str) -> None:
        entries = {key: entry for key, entry in self.registry.load().items() if entry["status"] == run_id}
        if not entries:
            return
        first = next((entry for entry in entries.values() if self._can_collect(entry)), None)
        if first is None:
            return
        identifier = first.get("submission_id", run_id)
        record = self.journal.read(identifier)
        record.update(run_id=run_id, journal_id=identifier,
                      requested_profiles=sorted(entries), requests=entries)
        if record.get("phase") != "collected":
            try:
                run = apify.get_run(run_id)
                status = str(run.get("status") or "")
                if not status:
                    raise InfrastructureError(
                        "Actor response has no status", kind=Kind.INVALID_RESPONSE,
                        provider="apify", operation="get_run",
                    )
                if status not in _TERMINAL:
                    return
                payloads = apify.run_items(run) if status == "SUCCEEDED" else []
                # Preserve evidence before profile writes or registry changes.
                has_errors = status != "SUCCEEDED" or not payloads or any(
                    not isinstance(payload, dict) or not (
                        linkedin_profile_not_found(payload) or _usable_profile(payload)
                    ) for payload in payloads
                )
                returned = {_requested_identity(payload, entries) for payload in payloads if isinstance(payload, dict)}
                has_errors = has_errors or bool(set(entries) - returned)
                record.update(phase="collected", run=run, results=payloads,
                              collected_at=self.clock())
                if has_errors:
                    try:
                        record["actor_log"] = apify.run_log(run_id)
                        record.pop("actor_log_error", None)
                    except InfrastructureError as error:
                        # Available good profiles must still reach callers.
                        # Retain the remote run while diagnostics are incomplete.
                        record["actor_log_error"] = _error(error)
                self.journal.write(identifier, record)
            except (InfrastructureError, RuntimeError) as error:
                self._collection_error(run_id, record, error)
                return
        self._reconcile(apify, run_id, entries, record)

    def _reconcile(self, apify, run_id: str, entries: dict, record: dict) -> None:
        resolved, absent = set(), set()
        errors = {}
        status = record["run"]["status"]
        claims = {}
        for payload in record["results"]:
            if isinstance(payload, dict) and _usable_profile(payload):
                requested = _requested_identity(payload, entries)
                canonical = profile_linkedin_id(payload)
                if requested and canonical:
                    claims.setdefault(requested, set()).add(canonical)
        ambiguous = {key for key, values in claims.items() if len(values) > 1}
        canonical_ids = dict(record.get("canonical_ids", {}))
        verified_aliases = dict(record.get("verified_aliases", {}))
        for payload in record["results"]:
            if not isinstance(payload, dict):
                continue
            identity = _requested_identity(payload, entries)
            if identity not in entries or identity in resolved:
                continue
            if identity in ambiguous:
                errors[identity] = _error(ValueError("Multiple different profiles claim this request"))
                continue
            canonical = profile_linkedin_id(payload)
            if linkedin_profile_not_found(payload):
                absent.add(identity)
                errors.pop(identity, None)
            elif not canonical or not _usable_profile(payload):
                errors[identity] = _result_error(payload)
            else:
                try:
                    stored = self.store_profile(payload, entries[identity].get("datasets", []))
                except ValueError as error:
                    errors[identity] = _error(error)
                    logger.warning("Cannot store LinkedIn profile %s: %s", identity, error)
                    continue
                if stored:
                    canonical_ids[identity] = canonical
                    if profile_redirect(payload) == (identity, canonical):
                        verified_aliases[identity] = canonical
                    resolved.add(identity)
                    absent.discard(identity)
                    errors.pop(identity, None)
        unknown = _error(InfrastructureError(
            f"Actor status {status}; no usable result for requested profile",
            kind=Kind.TIMEOUT if status == "TIMED-OUT" else Kind.INVALID_RESPONSE,
            provider="linkedin", operation="collect",
        ))
        for identity in set(entries) - resolved - absent:
            errors.setdefault(identity, unknown)
        # Keep the collected phase replayable until registry reconciliation finishes.
        record.update(canonical_ids=canonical_ids, verified_aliases=verified_aliases)
        if verified_aliases:
            self.journal.publish_aliases(record["journal_id"], record)
        # All writes must finish before any successful request is removed.
        for identity in resolved:
            self.registry.remove_identity(identity)
        self.registry.set_status(sorted(absent), STATUS_NOT_FOUND)
        for identity, error in errors.items():
            self._fail([identity], error, run_id=run_id)
        record.update(phase="reconciled", resolved=sorted(resolved), not_found=sorted(absent),
                      errors=errors, canonical_ids=canonical_ids, finished_at=self.clock())
        self.journal.write(record["journal_id"], record)
        if not record.get("actor_log_error"):
            apify.delete_run(run_id)
        logger.info("Collected LinkedIn run %s: %d saved, %d not found, %d failed",
                    run_id, len(resolved), len(absent), len(errors))
