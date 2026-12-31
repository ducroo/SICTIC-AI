"""Offline regressions for the shared paid-work and result lifecycle."""

import json
import multiprocessing
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from lib.infrastructure.errors import InfrastructureError, InfrastructureErrorKind as Kind
from lib.people.linkedin.acquisition import LinkedInAcquisitionCoordinator, acquisition_lock
from lib.people.linkedin.identity import profile_linkedin_id
from lib.people.linkedin.registry import LinkedInRegistry

SETTINGS = {"max_attempts": 3, "retry_delays_seconds": [10, 20]}


def failure(kind):
    return InfrastructureError("Provider failure", kind=kind, provider="apify", operation="test")


def register(registry, identity="jane", dataset="one", **metadata):
    registry.upsert(identity, dataset=dataset, full_name=identity.title(), linkedin_id=identity)
    if metadata:
        registry.update(lambda entries: entries[identity].update(metadata))


class Actor:
    def __init__(self, results=None, *, status="SUCCEEDED"):
        self.results = results if results is not None else [{"publicIdentifier": "jane", "fullName": "Jane Doe"}]
        self.status = status
        self.calls = []
        self.launch_error = None
        self.collection_error = None
        self.on_wait = None

    def start_actor(self, **kwargs):
        self.calls.append(("start", kwargs))
        if self.launch_error:
            raise self.launch_error
        return "run-one"

    def wait_for_run(self, run_id, seconds):
        self.calls.append(("wait", run_id))
        if self.on_wait:
            self.on_wait()

    def get_run(self, run_id):
        self.calls.append(("get", run_id))
        if self.collection_error:
            raise self.collection_error
        return {"id": run_id, "status": self.status, "defaultDatasetId": "results-one"}

    def run_items(self, run):
        self.calls.append(("items", run["id"]))
        return self.results

    def run_log(self, run_id):
        self.calls.append(("log", run_id))
        return "Actor diagnostic log: enrichment failed"

    def delete_run(self, run_id):
        self.calls.append(("delete", run_id))


def coordinator(tmp_path, actor=None, *, store=None, clock=None, dataset="one"):
    registry = LinkedInRegistry(tmp_path / "registry.json")
    actor = actor or Actor()
    saved = []
    def save(payload, datasets):
        saved.append((payload, datasets))
        return profile_linkedin_id(payload)
    instance = LinkedInAcquisitionCoordinator(
        registry, dataset_name=dataset, store_profile=store or save,
        apify_factory=lambda: actor, settings=SETTINGS,
        clock=clock or (lambda: 100.0),
    )
    return instance, registry, actor, saved


def records(tmp_path):
    return [json.loads(path.read_text()) for path in (tmp_path / "linkedin_runs").glob("*.json")]


def test_submission_uses_harvest_input_contract_and_records_provider(tmp_path):
    instance, registry, actor, _ = coordinator(tmp_path)
    register(registry)
    instance.process()
    assert actor.calls[0] == ("start", {
        "actor_id": "harvestapi/linkedin-profile-scraper",
        "run_input": {
            "urls": ["https://www.linkedin.com/in/jane/"],
            "profileScraperMode": "Profile details no email ($4 per 1k)",
        },
    })
    record = records(tmp_path)[0]
    assert record["actor"] == "harvestapi/linkedin-profile-scraper"
    assert record["input"] == actor.calls[0][1]["run_input"]


def test_original_query_completes_requested_handle_and_keeps_canonical_payload(tmp_path):
    payload = {"publicIdentifier": "eglė", "id": "ACoEgle", "fullName": "Eglė",
               "originalQuery": {"url": "https://linkedin.com/in/egl%C4%97-123456ab/"}}
    instance, registry, actor, saved = coordinator(tmp_path, Actor([payload]))
    register(registry, "eglė-123456ab", dataset="one")
    instance.process()
    assert registry.load() == {}
    assert saved == [(payload, ["one"])]
    assert records(tmp_path)[0]["canonical_ids"] == {"eglė-123456ab": "eglė"}
    assert actor.calls[-1] == ("delete", "run-one")


def test_batch_request_provenance_wins_over_output_order(tmp_path):
    payloads = [{"publicIdentifier": name, "fullName": name.title(),
                 "originalQuery": {"url": f"https://linkedin.com/in/{name}-123abc/"}}
                for name in ["ann", "jane"]]
    instance, registry, actor, saved = coordinator(tmp_path, Actor(payloads))
    register(registry, "jane-123abc", dataset="one")
    register(registry, "ann-123abc", dataset="two")
    instance.process()
    assert registry.load() == {}
    assert saved == [(payloads[0], ["two"]), (payloads[1], ["one"])]


@pytest.mark.parametrize("query", [None, {"url": "https://linkedin.com/in/not-requested/"},
                                   {"url": "https://example.org/in/jane/"}])
def test_different_returned_handle_needs_request_provenance(tmp_path, query):
    payload = {"publicIdentifier": "jane", "fullName": "Jane Doe"}
    if query is not None:
        payload["originalQuery"] = query
    instance, registry, actor, saved = coordinator(tmp_path, Actor([payload]))
    register(registry, "jane-123abc")
    instance.process()
    assert saved == []
    assert registry.load()["jane-123abc"]["status"] == "failed"


def test_conflicting_results_for_one_request_do_not_write_profiles(tmp_path):
    results = [{"publicIdentifier": name, "fullName": "Jane Doe",
                "originalQuery": {"url": "https://linkedin.com/in/jane-old/"}}
               for name in ["jane-one", "jane-two"]]
    instance, registry, actor, saved = coordinator(tmp_path, Actor(results))
    register(registry, "jane-old")
    instance.process()
    assert saved == []
    assert registry.load()["jane-old"]["status"] == "failed"


def test_unidentified_result_does_not_hide_a_valid_profile_for_the_same_request(tmp_path):
    original_query = {"url": "https://linkedin.com/in/jane-old/"}
    valid = {"publicIdentifier": "jane", "fullName": "Jane Doe", "originalQuery": original_query}
    results = [{"fullName": "Incomplete record", "originalQuery": original_query}, valid]
    instance, registry, actor, saved = coordinator(tmp_path, Actor(results))
    register(registry, "jane-old")
    instance.process()
    assert registry.load() == {}
    assert saved == [(valid, ["one"])]


def test_redirected_request_completes_only_after_all_profile_writes_succeed(tmp_path):
    payload = {"publicIdentifier": "jane", "fullName": "Jane Doe",
               "originalQuery": {"url": "https://linkedin.com/in/jane-old/"}}
    def fail_store(*_args):
        raise OSError("disk error")
    instance, registry, actor, saved = coordinator(tmp_path, Actor([payload]), store=fail_store)
    register(registry, "jane-old")
    with pytest.raises(OSError):
        instance.process()
    assert registry.load()["jane-old"]["status"] == "run-one"
    assert not any(call[0] == "delete" for call in actor.calls)


def test_harvest_access_error_is_a_failure_not_confirmed_absence(tmp_path):
    instance, registry, actor, saved = coordinator(tmp_path, Actor([
        {"inputUrl": "https://www.linkedin.com/in/jane/", "error": "Failed to access this profile"},
    ]))
    register(registry)
    instance.process()
    assert saved == []
    assert registry.load()["jane"]["status"] == "failed"
    assert registry.load()["jane"]["next_retry_at"] is None
    assert records(tmp_path)[0]["results"][0]["inputUrl"].endswith("/jane/")


def test_preexisting_dev_fusion_run_is_collected_without_resubmitting(tmp_path):
    instance, registry, actor, saved = coordinator(tmp_path)
    register(registry, status="legacy-run", submission_id="legacy-submission")
    instance.journal.write("legacy-submission", {
        "phase": "submitted", "actor": "dev_fusion/Linkedin-Profile-Scraper",
        "run_id": "legacy-run", "requested_profiles": ["jane"],
    })

    instance.process(submit_open=False)

    assert len(saved) == 1
    assert registry.load() == {}
    assert not any(name == "start" for name, _ in actor.calls)
    assert records(tmp_path)[0]["actor"] == "dev_fusion/Linkedin-Profile-Scraper"
    assert actor.calls[-1] == ("delete", "legacy-run")


def test_competing_callers_submit_and_collect_a_profile_once(tmp_path):
    instance, registry, actor, saved = coordinator(tmp_path)
    register(registry)
    barrier = threading.Barrier(2)
    actor.on_wait = lambda: barrier.wait(timeout=10)
    other, _, _, _ = coordinator(tmp_path, actor, store=instance.store_profile)

    def compete():
        barrier.wait(timeout=10)
        other.process()

    with ThreadPoolExecutor(2) as pool:
        peer = pool.submit(compete)
        instance.process()
        peer.result(timeout=10)

    assert [name for name, _ in actor.calls].count("start") == 1
    assert [name for name, _ in actor.calls].count("get") == 1
    assert [name for name, _ in actor.calls].count("delete") == 1
    assert len(saved) == 1
    assert registry.load() == {}


def test_late_dataset_joins_without_overwriting_run_id(tmp_path):
    instance, registry, actor, saved = coordinator(tmp_path)
    register(registry)
    def join():
        with acquisition_lock(registry):
            register(registry, dataset="two")
            assert registry.load()["jane"]["status"] == "run-one"
    actor.on_wait = join
    instance.process()
    assert saved[0][1] == ["one", "two"]


def _process_peer(registry_path, entered, release):
    registry = LinkedInRegistry(registry_path)
    with acquisition_lock(registry):
        entered.set()
        if not release.wait(15):
            raise RuntimeError("Peer coordination test timed out")


def test_lock_serializes_independent_processes(tmp_path):
    context = multiprocessing.get_context("spawn")
    registry = LinkedInRegistry(tmp_path / "registry.json")
    entered, release = context.Event(), context.Event()
    peer = context.Process(target=_process_peer, args=(registry.path, entered, release))
    peer.start()
    acquired = threading.Event()
    def acquire():
        with acquisition_lock(registry):
            acquired.set()
    try:
        assert entered.wait(15)
        with ThreadPoolExecutor(1) as pool:
            waiter = pool.submit(acquire)
            assert not acquired.wait(0.15)
            release.set()
            waiter.result(timeout=15)
        peer.join(15)
        assert peer.exitcode == 0
        assert acquired.is_set()
    finally:
        release.set()
        if peer.is_alive():
            peer.terminate()
        peer.join(15)


@pytest.mark.parametrize("results", [[], [{"publicIdentifier": "jane"}], [{"url": "https://linkedin.com/in/other", "fullName": "Other"}]])
def test_empty_incomplete_and_unmatched_results_are_archived_not_retried(tmp_path, results):
    instance, registry, actor, saved = coordinator(tmp_path, Actor(results))
    register(registry)
    instance.process()
    entry = registry.load()["jane"]
    assert entry["status"] == "failed"
    assert entry["last_error_kind"] == "invalid_response"
    assert entry["next_retry_at"] is None
    assert saved == []
    record = records(tmp_path)[0]
    assert record["results"] == results
    assert record["actor_log"]
    assert record["errors"]["jane"]["kind"] == "invalid_response"
    assert actor.calls[-1] == ("delete", "run-one")
    instance.process()
    assert len([call for call in actor.calls if call[0] == "start"]) == 1


def test_partial_results_keep_good_profiles_and_classify_each_failure(tmp_path):
    results = [{"publicIdentifier": "jane", "fullName": "Jane Doe"},
               {"publicIdentifier": "missing", "statusCode": 404},
               {"publicIdentifier": "busy", "statusCode": 429, "error": "Rate limited"}]
    instance, registry, actor, saved = coordinator(tmp_path, Actor(results))
    for identity in ["jane", "missing", "busy", "omitted"]:
        register(registry, identity)
    instance.process()
    entries = registry.load()
    assert "jane" not in entries
    assert entries["missing"]["status"] == "not_found"
    assert entries["busy"]["last_error_kind"] == "rate_limit"
    assert entries["busy"]["next_retry_at"] == 110
    assert entries["omitted"]["next_retry_at"] is None
    assert len(saved) == 1


@pytest.mark.parametrize("kind,retryable", [(Kind.RATE_LIMIT, True), (Kind.RESOURCE_BUSY, True),
    (Kind.AUTHENTICATION, False), (Kind.PERMISSION_DENIED, False),
    (Kind.INVALID_RESPONSE, False), (Kind.TIMEOUT, False), (Kind.SERVICE_UNAVAILABLE, False)])
def test_submission_retries_only_definite_transient_rejections(tmp_path, kind, retryable):
    now = [100.0]
    instance, registry, actor, _ = coordinator(tmp_path, clock=lambda: now[0])
    register(registry)
    actor.launch_error = failure(kind)
    instance.process()
    entry = registry.load()["jane"]
    assert entry["attempt_count"] == 1
    assert (entry["next_retry_at"] == 110) == retryable
    assert records(tmp_path)[0]["error"]["kind"] == kind
    instance.process()
    assert len(actor.calls) == 1
    if retryable:
        now[0] = 110
        instance.process()
        assert registry.load()["jane"]["next_retry_at"] == 130
        now[0] = 130
        instance.process()
        assert registry.load()["jane"]["attempt_count"] == 3
        assert registry.load()["jane"]["next_retry_at"] is None
        now[0] = 1000
        instance.process()
        assert len(actor.calls) == 3


def test_legacy_failures_are_not_automatically_retried(tmp_path):
    instance, registry, actor, _ = coordinator(tmp_path)
    register(registry, status="failed")
    instance.process()
    assert actor.calls == []


def test_wait_timeout_keeps_existing_run_without_resubmitting(tmp_path):
    instance, registry, actor, _ = coordinator(tmp_path, Actor(status="RUNNING"))
    register(registry)
    actor.on_wait = lambda: (_ for _ in ()).throw(failure(Kind.TIMEOUT))
    instance.process()
    instance.process()
    assert registry.load()["jane"]["status"] == "run-one"
    assert [name for name, _ in actor.calls].count("start") == 1


def test_collection_errors_back_off_and_never_resubmit_known_run(tmp_path):
    now = [100.0]
    instance, registry, actor, _ = coordinator(tmp_path, clock=lambda: now[0])
    register(registry)
    actor.collection_error = failure(Kind.SERVICE_UNAVAILABLE)
    instance.process()
    instance.process()
    assert [name for name, _ in actor.calls].count("get") == 1
    for timestamp in [110, 130, 1000]:
        now[0] = timestamp
        instance.process()
    assert [name for name, _ in actor.calls].count("get") == 3
    assert [name for name, _ in actor.calls].count("start") == 1
    assert not any(name == "delete" for name, _ in actor.calls)
    assert registry.load()["jane"]["status"] == "run-one"


def test_profile_write_failure_keeps_run_and_replays_local_results(tmp_path):
    def fail_write(*args):
        raise OSError("Disk full")
    instance, registry, actor, _ = coordinator(tmp_path, store=fail_write)
    register(registry)
    with pytest.raises(OSError, match="Disk full"):
        instance.process()
    assert registry.load()["jane"]["status"] == "run-one"
    assert records(tmp_path)[0]["phase"] == "collected"
    assert not any(name == "delete" for name, _ in actor.calls)
    recovered, _, _, saved = coordinator(tmp_path, actor)
    actor.collection_error = AssertionError("Already collected; use journal")
    recovered.process()
    assert len(saved) == 1
    assert registry.load() == {}
    assert actor.calls[-1] == ("delete", "run-one")


def test_alias_index_failure_keeps_run_and_replays_verified_redirect(tmp_path, monkeypatch):
    payload = {
        "publicIdentifier": "jane", "fullName": "Jane Doe",
        "originalQuery": {"url": "https://linkedin.com/in/jane-old/"},
    }
    instance, registry, actor, _ = coordinator(tmp_path, Actor([payload]))
    register(registry, "jane-old")
    write = instance.journal._write

    def fail_alias_write(path, record):
        if path == instance.journal.alias_path and "jane-old" in record:
            raise OSError("Disk full")
        write(path, record)

    with monkeypatch.context() as patch:
        patch.setattr(instance.journal, "_write", fail_alias_write)
        with pytest.raises(OSError, match="Disk full"):
            instance.process()

    assert registry.load()["jane-old"]["status"] == "run-one"
    assert records(tmp_path)[0]["verified_aliases"] == {"jane-old": "jane"}
    assert not any(name == "delete" for name, _ in actor.calls)
    actor.collection_error = AssertionError("Already collected; use journal")
    instance.process()
    assert instance.journal.alias_lookup() == {"jane-old": ["jane"]}
    assert registry.load() == {}
    assert [name for name, _ in actor.calls].count("start") == 1


def test_filename_conflict_fails_only_its_request_and_keeps_local_evidence(tmp_path):
    collision = {"publicIdentifier": "-laurensample", "fullName": "Lauren Sample",
                 "originalQuery": {"url": "https://linkedin.com/in/laurensample/"}}
    valid = {"publicIdentifier": "jane", "fullName": "Jane Doe"}
    saved = []
    def save(payload, datasets):
        if payload is collision:
            raise ValueError("LinkedIn filename collision at 'laurensample.json'")
        saved.append((payload, datasets))
        return payload["publicIdentifier"]
    instance, registry, actor, _ = coordinator(tmp_path, Actor([collision, valid]), store=save)
    register(registry, "laurensample")
    register(registry, "jane")
    instance.process()
    assert saved == [(valid, ["one"])]
    assert set(registry.load()) == {"laurensample"}
    failed = registry.load()["laurensample"]
    assert failed["status"] == "failed"
    assert "filename collision" in failed["last_error"]
    assert failed["next_retry_at"] is None
    journal = records(tmp_path)[0]
    assert journal["phase"] == "reconciled"
    assert journal["results"] == [collision, valid]
    assert journal["canonical_ids"] == {"jane": "jane"}
    assert journal["errors"]["laurensample"]["kind"] == str(Kind.INVALID_RESPONSE)
    instance.process()
    assert sum(name == "start" for name, _ in actor.calls) == 1


def test_archive_write_failure_preserves_remote_run(tmp_path, monkeypatch):
    instance, registry, actor, _ = coordinator(tmp_path, Actor([]))
    register(registry, status="existing-run")
    monkeypatch.setattr(instance.journal, "write", lambda *args: (_ for _ in ()).throw(OSError("Disk full")))
    with pytest.raises(OSError, match="Disk full"):
        instance.process()
    assert registry.load()["jane"]["status"] == "existing-run"
    assert not any(name == "delete" for name, _ in actor.calls)


def test_registry_commit_failure_preserves_remote_run_and_cached_results(tmp_path, monkeypatch):
    instance, registry, actor, saved = coordinator(tmp_path)
    register(registry)
    monkeypatch.setattr(registry, "remove_identity", lambda *args: (_ for _ in ()).throw(OSError("Disk full")))
    with pytest.raises(OSError, match="Disk full"):
        instance.process()
    assert len(saved) == 1
    assert registry.load()["jane"]["status"] == "run-one"
    assert not any(name == "delete" for name, _ in actor.calls)


def test_submission_acceptance_recovers_from_journal_before_resubmission(tmp_path, monkeypatch):
    instance, registry, actor, saved = coordinator(tmp_path)
    register(registry)
    original_update = registry.update
    def interrupt_attach(mutator):
        if mutator.__name__ == "attach":
            raise OSError("Interrupted registry commit")
        return original_update(mutator)
    monkeypatch.setattr(registry, "update", interrupt_attach)
    with pytest.raises(OSError):
        instance.process()
    assert registry.load()["jane"]["status"] == "open"
    monkeypatch.setattr(registry, "update", original_update)
    instance.process()
    assert len(saved) == 1
    assert [name for name, _ in actor.calls].count("start") == 1


def test_interrupted_submission_without_run_id_requires_explicit_recovery(tmp_path):
    instance, registry, actor, _ = coordinator(tmp_path)
    register(registry, submission_id="interrupted", status="open")
    instance.journal.write("interrupted", {"phase": "submitting"})
    instance.process()
    assert actor.calls == []
    assert registry.load()["jane"]["status"] == "failed"
    assert registry.load()["jane"]["next_retry_at"] is None


def test_unavailable_actor_log_keeps_remote_evidence_but_saves_good_profiles(tmp_path):
    results = [{"publicIdentifier": "jane", "fullName": "Jane Doe"}]
    instance, registry, actor, saved = coordinator(tmp_path, Actor(results))
    register(registry)
    register(registry, "omitted")
    actor.run_log = lambda *args: (_ for _ in ()).throw(failure(Kind.SERVICE_UNAVAILABLE))
    instance.process()
    assert len(saved) == 1
    assert "jane" not in registry.load()
    assert records(tmp_path)[0]["actor_log_error"]["kind"] == "service_unavailable"
    assert not any(name == "delete" for name, _ in actor.calls)


def test_failed_actor_is_archived_with_logs_before_remote_deletion(tmp_path):
    instance, registry, actor, saved = coordinator(tmp_path, Actor(status="FAILED"))
    register(registry)
    def delete(run_id):
        record = records(tmp_path)[0]
        assert record["phase"] == "reconciled"
        assert record["run"]["status"] == "FAILED"
        assert record["actor_log"]
        assert registry.load()["jane"]["status"] == "failed"
    actor.delete_run = delete
    instance.process()
    assert saved == []
    assert registry.load()["jane"]["next_retry_at"] is None


def test_actor_timeout_retries_later_but_permission_error_does_not(tmp_path):
    now = [100.0]
    instance, registry, actor, _ = coordinator(tmp_path, Actor(status="TIMED-OUT"), clock=lambda: now[0])
    register(registry)
    instance.process()
    assert registry.load()["jane"]["next_retry_at"] == 110
    actor.status = "SUCCEEDED"
    actor.results = [{"publicIdentifier": "jane", "statusCode": 403, "error": "Subscription required"}]
    now[0] = 110
    instance.process()
    assert registry.load()["jane"]["attempt_count"] == 2
    assert registry.load()["jane"]["last_error_kind"] == "permission_denied"
    assert registry.load()["jane"]["next_retry_at"] is None


def test_programming_errors_are_not_silently_marked_as_service_failures(tmp_path):
    instance, registry, actor, _ = coordinator(tmp_path)
    register(registry)
    actor.launch_error = TypeError("Programming mistake")
    with pytest.raises(TypeError):
        instance.process()
    assert not any(name == "delete" for name, _ in actor.calls)


def test_selecting_one_collection_retry_unblocks_a_shared_run(tmp_path):
    from lib.people.linkedin.maintenance import retry_profiles
    instance, registry, actor, saved = coordinator(tmp_path, Actor([
        {"publicIdentifier": "blocked", "fullName": "Blocked Person"},
        {"publicIdentifier": "selected", "fullName": "Selected Person"},
    ]))
    for identity in ["blocked", "selected"]:
        register(registry, identity, status="existing-run", collection_attempt_count=3,
                 next_collection_at=None)
    retry_profiles(["selected"], registry=registry)
    instance.process()
    assert len(saved) == 2
    assert not any(name == "start" for name, _ in actor.calls)
    assert registry.load() == {}


def test_known_run_with_missing_credentials_is_blocked_without_repeated_initialization(tmp_path):
    instance, registry, actor, _ = coordinator(tmp_path)
    register(registry, status="existing-run")
    calls = []
    def unavailable():
        calls.append(True)
        raise failure(Kind.AUTHENTICATION)
    instance.apify_factory = unavailable
    instance.process()
    instance.process()
    assert calls == [True]
    assert registry.load()["jane"]["last_error_kind"] == "authentication"
    assert registry.load()["jane"]["status"] == "existing-run"
    assert actor.calls == []
