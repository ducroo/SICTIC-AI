import pytest

from lib.infrastructure.errors import InfrastructureError
from lib.people.linkedin import LinkedInResolver
from lib.people.model import Person
from lib.people.linkedin.journal import LinkedInRunJournal
from lib.people.linkedin.registry import LinkedInRegistry


@pytest.fixture(autouse=True)
def isolated_registry(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "lib.people.linkedin.registry.default_registry_path",
        lambda: tmp_path / "registry.json",
    )



class _FakeProfileStore:
    def load_all(self):
        return {}


class _FakeApify:
    def __init__(self):
        self.calls = []

    def start_actor(self, *, actor_id, run_input):
        self.calls.append(("start", actor_id, run_input))
        return "run-1"

    def wait_for_run(self, run_id, wait_seconds):
        self.calls.append(("wait", run_id, wait_seconds))

    def get_run(self, run_id):
        self.calls.append(("get", run_id))
        return {"id": run_id, "status": "RUNNING"}


class _RefusingApify(_FakeApify):
    def start_actor(self, *, actor_id, run_input):
        self.calls.append(("start", actor_id, run_input))
        raise RuntimeError("subscription required")


class _CompletedApify(_FakeApify):
    def __init__(self, payloads):
        super().__init__()
        self.payloads = payloads

    def get_run(self, run_id):
        self.calls.append(("get", run_id))
        return {
            "id": run_id,
            "status": "SUCCEEDED",
            "defaultDatasetId": "dataset-1",
        }

    def run_items(self, run):
        self.calls.append(("items", run["id"]))
        return self.payloads

    def run_log(self, run_id):
        return "Actor diagnostic log"

    def delete_run(self, run_id):
        self.calls.append(("delete", run_id))


def _resolver(apify, registry=None):
    resolver = LinkedInResolver.__new__(LinkedInResolver)
    resolver.dataset_name = "example"
    resolver.profiles = {}
    resolver.registry = registry or LinkedInRegistry()
    resolver._journal = LinkedInRunJournal(resolver.registry.path.parent / 'linkedin_runs')
    resolver._aliases = None
    resolver._apify_factory = lambda: apify
    resolver.wait_seconds = 60
    resolver.profile_store = _FakeProfileStore()
    return resolver


def test_successful_profiles_are_attached_before_unresolved_error(mocker):
    resolver = _resolver(_FakeApify())
    people = [Person(linkedin_id="resolved-id"), Person(linkedin_id="pending-id")]

    def collect():
        resolver.profiles["resolved-id"] = {"publicIdentifier": "resolved-id", "fullName": "Resolved Person"}
        resolver.registry.remove_identity("resolved-id")
        resolver.registry.set_status(["pending-id"], "failed")

    mocker.patch.object(resolver, "_process_outstanding_profiles", side_effect=collect)
    with pytest.raises(InfrastructureError, match="manual retrieval"):
        resolver.get_profiles(people)
    assert people[0].full_name == "Resolved Person"
    assert people[0].linkedin_profile["publicIdentifier"] == "resolved-id"
    assert resolver.registry.load()["pending-id"]["status"] == "failed"


def test_cached_profile_enriches_existing_person():
    resolver = _resolver(_FakeApify())
    resolver.profiles = {
        "testerp": {
            "fullName": "Patrick S.",
            "email": "linkedin@example.com",
        }
    }
    person = Person(
        full_name="Patrick Tester",
        linkedin_id="testerp",
        email_addresses=["patrick@example.com"],
    )

    assert resolver.get_profiles([person]) == [person]
    assert person.full_name == "Patrick S."
    assert person.linkedin_profile["fullName"] == "Patrick S."
    assert person.email_addresses == [
        "patrick@example.com",
        "linkedin@example.com",
    ]


def test_cached_profile_matches_unicode_normalized_linkedin_id():
    resolver = _resolver(_FakeApify())
    resolver.profiles = {
        "florian-müster-123456ab": {"fullName": "Florian Müster"}
    }
    person = Person(linkedin_id="florian-müster-123456ab")

    assert resolver.get_profiles([person]) == [person]
    assert person.linkedin_profile == {"fullName": "Florian Müster"}


def test_linkedin_scrape_uses_one_batch_and_records_run_id():
    apify = _FakeApify()
    resolver = _resolver(apify)

    with pytest.raises(InfrastructureError, match="still being processed"):
        resolver.get_profiles([Person(full_name="Jane Doe", linkedin_id="jane-doe")])

    assert apify.calls == [
        (
            "start",
            "harvestapi/linkedin-profile-scraper",
            {
                "urls": ["https://www.linkedin.com/in/jane-doe/"],
                "profileScraperMode": "Profile details no email ($4 per 1k)",
            },
        ),
        ("wait", "run-1", 60),
        ("get", "run-1"),
    ]
    assert resolver.registry.load()["jane-doe"]["status"] == "run-1"


def test_refused_apify_batch_marks_profile_failed():
    resolver = _resolver(_RefusingApify())

    with pytest.raises(InfrastructureError, match="manual retrieval"):
        resolver.get_profiles([Person(linkedin_id="jane-doe")])

    assert resolver.registry.load()["jane-doe"]["status"] == "failed"


def test_apify_initialization_failure_marks_profile_failed():
    resolver = _resolver(_FakeApify())

    def unavailable_apify():
        raise RuntimeError("APIFY_KEY is unavailable")

    resolver._apify_factory = unavailable_apify
    with pytest.raises(InfrastructureError, match="manual retrieval"):
        resolver.get_profiles([Person(linkedin_id="jane-doe")])

    assert resolver.registry.load()["jane-doe"]["status"] == "failed"


def test_explicit_missing_profile_is_marked_not_found():
    apify = _CompletedApify(
        [{"publicIdentifier": "missing-person", "not_found": True}]
    )
    resolver = _resolver(apify)
    person = Person(linkedin_id="missing-person")

    assert resolver.get_profiles([person]) == [person]
    assert resolver.registry.load()["missing-person"]["status"] == "not_found"
    assert ("delete", "run-1") in apify.calls


def test_generic_profile_error_is_failed_not_not_found():
    apify = _CompletedApify(
        [{"publicIdentifier": "jane-doe", "error": "quota exceeded"}]
    )
    resolver = _resolver(apify)

    with pytest.raises(InfrastructureError, match="manual retrieval"):
        resolver.get_profiles([Person(linkedin_id="jane-doe")])

    assert resolver.registry.load()["jane-doe"]["status"] == "failed"


def test_existing_runs_are_checked_after_waiting_for_new_batch():
    apify = _FakeApify()
    registry = LinkedInRegistry()
    registry.upsert("older-person", dataset="older-dataset", full_name="Older Person",
                    linkedin_id="older-person", status="older-run")
    resolver = _resolver(apify, registry)

    with pytest.raises(InfrastructureError, match="still being processed"):
        resolver.get_profiles([Person(linkedin_id="new-person")])

    wait_index = apify.calls.index(("wait", "run-1", 60))
    get_indexes = [
        index for index, call in enumerate(apify.calls) if call[0] == "get"
    ]
    assert get_indexes
    assert all(wait_index < index for index in get_indexes)


def test_blank_linkedin_id_is_not_registered_or_scraped():
    resolver = _resolver(_FakeApify())
    resolver.profiles = {}
    person = Person(
        full_name="Samuel Sample",
        linkedin_id="",
        email_addresses=["samuel@example.com"],
    )

    assert resolver.get_profiles([person]) == [person]


def test_collect_pending_profiles_does_not_submit_open_requests():
    apify = _FakeApify()
    resolver = _resolver(apify)
    resolver.registry.upsert("jane-doe", dataset="example", full_name="Jane Doe", linkedin_id="jane-doe", status="open")
    pending = resolver.collect_pending_profiles()
    assert [person.linkedin_id for person in pending] == ["jane-doe"]
    assert apify.calls == []


def test_resolve_pending_checks_running_actor_once_without_resubmitting():
    apify = _FakeApify()
    resolver = _resolver(apify)
    resolver.registry.upsert("jane-doe", dataset="example", full_name="Jane Doe", linkedin_id="jane-doe", status="existing-run")
    with pytest.raises(InfrastructureError, match="still being processed"):
        resolver.resolve_pending_profiles()
    assert apify.calls == [("get", "existing-run")]


def test_resolve_pending_collects_completed_actor_in_one_pass(mocker):
    apify = _CompletedApify([{"publicIdentifier": "jane-doe", "fullName": "Jane Doe"}])
    resolver = _resolver(apify)
    resolver.registry.upsert("jane-doe", dataset="example", full_name="Jane Doe", linkedin_id="jane-doe", status="existing-run")
    mocker.patch.object(resolver, "_store_profile", return_value="jane-doe")
    resolver.resolve_pending_profiles()
    assert apify.calls == [("get", "existing-run"), ("items", "existing-run"), ("delete", "existing-run")]
    assert resolver.registry.load() == {}


def test_resolve_pending_ignores_other_datasets_and_confirmed_absence():
    apify = _FakeApify()
    resolver = _resolver(apify)
    resolver.registry.upsert("other", dataset="other", full_name="Other", linkedin_id="other", status="open")
    resolver.registry.upsert("missing", dataset="example", full_name="Missing", linkedin_id="missing", status="not_found")
    resolver.resolve_pending_profiles()
    assert apify.calls == []


def test_collect_pending_profiles_checks_existing_runs_without_waiting():
    apify = _FakeApify()
    resolver = _resolver(apify)
    resolver.registry.upsert("jane-doe", dataset="example", full_name="Jane Doe", linkedin_id="jane-doe", status="existing-run")
    pending = resolver.collect_pending_profiles()
    assert [person.linkedin_id for person in pending] == ["jane-doe"]
    assert apify.calls == [("get", "existing-run")]
    assert resolver.registry.load()["jane-doe"]["status"] == "existing-run"


def test_collect_completed_profiles_stores_results_and_removes_registry_entry(mocker):
    apify = _CompletedApify([{"publicIdentifier": "jane-doe", "fullName": "Jane Doe"}])
    resolver = _resolver(apify)
    resolver.registry.upsert("jane-doe", dataset="example", full_name="Jane Doe", linkedin_id="jane-doe", status="existing-run")
    mocker.patch.object(resolver, "_store_profile", return_value="jane-doe")
    assert resolver.collect_pending_profiles() == []
    resolver._store_profile.assert_called_once_with(apify.payloads[0], ["example"])
    assert resolver.registry.load() == {}
    assert not any(call[0] in {"start", "wait"} for call in apify.calls)


def test_harvest_profile_is_stored_and_attached_using_the_existing_cache_contract(mock_env, tmp_path):
    import json
    from lib.datasets.paths import dataset_location_for_domain
    from lib.storage import get_storage

    storage = get_storage()
    location = dataset_location_for_domain("harvest-example", "startups")
    storage.mkdir(location.raw_rel)
    apify = _CompletedApify([{
        "publicIdentifier": "jane-doe",
        "linkedinUrl": "https://www.linkedin.com/in/jane-doe/",
        "firstName": "Jane",
        "lastName": "Doe",
        "headline": "Founder at Example",
        "experience": [{"position": "Founder", "companyName": "Example"}],
        "education": [{"schoolName": "Example University"}],
    }])
    registry = LinkedInRegistry(tmp_path / "harvest-registry.json")
    resolver = LinkedInResolver("harvest-example", storage=storage, registry=registry,
                                apify_factory=lambda: apify)
    person = Person(linkedin_id="jane-doe")

    assert resolver.get_profiles([person]) == [person]

    assert person.full_name == "Jane Doe"
    assert person.linkedin_profile["experience"][0]["position"] == "Founder"
    path = f"{location.raw_rel}/linkedin/jane-doe.json"
    payload = json.loads(storage.read_text(path))
    assert payload["firstName"] == "Jane"
    assert payload["education"][0]["schoolName"] == "Example University"
    assert "linkedinUrl" not in payload  # Existing shared cleaning stays in force.
    assert registry.load() == {}
    assert apify.calls[0][1] == "harvestapi/linkedin-profile-scraper"


def test_collection_keeps_old_and_returned_profiles_for_roster_discovery(mock_env, tmp_path):
    import json
    from lib.datasets.paths import dataset_location_for_domain
    from lib.storage import get_storage
    storage = get_storage()
    location = dataset_location_for_domain("redirect-example", "startups")
    storage.mkdir(location.raw_rel)
    old_id = "eglė-pavyzdžiūtė-phd-123456ab"
    new_id = "eglė-pavyzdžiūtė-phd"
    old_path = f"{location.raw_rel}/linkedin/{old_id}.json"
    original = json.dumps({"publicIdentifier": old_id, "fullName": "Eglė Pavyzdžiūtė"})
    storage.write_text(old_path, original)
    payload = {"publicIdentifier": new_id, "firstName": "Eglė", "lastName": "Pavyzdžiūtė",
               "originalQuery": {"url": f"https://www.linkedin.com/in/{old_id}/"}}
    apify = _CompletedApify([payload])
    registry = LinkedInRegistry(tmp_path / "requests.json")
    registry.upsert(old_id, dataset=location.slug, full_name="Eglė", linkedin_id=old_id, status="existing-run")
    resolver = LinkedInResolver(location.slug, storage=storage, registry=registry, apify_factory=lambda: apify)
    assert resolver.collect_pending_profiles() == []
    assert registry.load() == {}
    assert storage.read_text(old_path) == original
    assert json.loads(storage.read_text(f"{location.raw_rel}/linkedin/{new_id}.json"))["publicIdentifier"] == new_id
    assert {p.linkedin_id for p in resolver.get_cached_persons()} == {old_id, new_id}
    assert not any(call[0] == "start" for call in apify.calls)


def test_redirect_enriches_then_reuses_cached_profile_without_rescraping(mock_env, tmp_path):
    import json
    from lib.datasets.paths import dataset_location_for_domain
    from lib.storage import get_storage

    location = dataset_location_for_domain("redirect-example", "startups")
    storage = get_storage()
    storage.mkdir(location.raw_rel)
    registry = LinkedInRegistry(tmp_path / "requests.json")
    apify = _CompletedApify([{
        "publicIdentifier": "jane-current", "fullName": "Jane Doe",
        "originalQuery": {"url": "https://www.linkedin.com/in/jane-old/"},
    }])
    resolver = LinkedInResolver(location.slug, storage=storage, registry=registry, apify_factory=lambda: apify)
    person = Person(linkedin_id="jane-old")
    resolver.get_profiles([person])

    assert person.linkedin_id == "jane-current"
    assert person.linkedin_profile["publicIdentifier"] == "jane-current"
    assert registry.load() == {}
    journal = LinkedInRunJournal(tmp_path / "linkedin_runs")
    assert json.loads(journal.alias_path.read_text()) == {"jane-old": ["jane-current"]}
    assert len([call for call in apify.calls if call[0] == "start"]) == 1

    # A deployment with historical journals can recover without an existing index.
    record_path, = journal.directory.glob("*.json")
    historical = json.loads(record_path.read_text())
    historical.pop("verified_aliases")
    record_path.write_text(json.dumps(historical))
    journal.alias_path.unlink()
    apify.calls.clear()
    fresh = LinkedInResolver(location.slug, storage=storage, registry=registry, apify_factory=lambda: apify)
    rediscovered = Person(linkedin_id="jane-old")
    fresh.get_profiles([rediscovered])

    assert rediscovered.linkedin_id == "jane-current"
    assert rediscovered.linkedin_profile == person.linkedin_profile
    assert fresh.resolve_linkedin_id("unrelated") == "unrelated"
    assert apify.calls == []
    assert registry.load() == {}


def test_redirect_with_no_cached_profile_requests_current_handle(mock_env):
    apify = _FakeApify()
    resolver = _resolver(apify)
    resolver._journal.publish_aliases("previous", {"verified_aliases": {"jane-old": "jane-current"}})
    # Historical requests may still be present after a rebuild from old journals.
    resolver.registry.upsert("jane-old", dataset="example", full_name="Jane Doe", linkedin_id="jane-old")

    with pytest.raises(InfrastructureError, match="still being processed: jane-current"):
        resolver.get_profiles([Person(linkedin_id="jane-old")])

    start, = [call for call in apify.calls if call[0] == "start"]
    assert start[2]["urls"] == ["https://www.linkedin.com/in/jane-current/"]


@pytest.mark.parametrize(("aliases", "expected"), [
    ({"a": ["b"], "b": ["c"]}, "c"),
    ({"a": ["b"], "b": ["c", "d"]}, "a"),
    ({"a": ["b"], "b": ["a"]}, "a"),
])
def test_alias_lookup_handles_chains_conflicts_and_cycles(aliases, expected):
    from lib.people.linkedin.journal import resolve_linkedin_id

    assert resolve_linkedin_id("a", aliases) == expected
