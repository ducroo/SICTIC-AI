import json
from copy import deepcopy

import pytest

from lib.people.linkedin.store import LinkedInProfileStore


class _MemoryStorage:
    def __init__(self, files=None):
        self.files = files or {}

    def exists(self, path):
        return path in self.files or any(
            name.startswith(f"{path}/") for name in self.files
        )

    def list(self, path, suffix=""):
        prefix = f"{path}/"
        return [
            name.removeprefix(prefix)
            for name in self.files
            if name.startswith(prefix) and name.endswith(suffix)
        ]

    def read_text(self, path):
        return self.files[path]

    def mkdir(self, _path):
        pass

    def write_text(self, path, content):
        self.files[path] = content


def test_profile_store_cleans_new_profiles_before_writing():
    storage = _MemoryStorage()
    store = LinkedInProfileStore(storage, "profiles")

    stored = store.write(
        "jane-doe",
        {
            "fullName": "Jane Doe",
            "profileUrl": "https://linkedin.com/in/jane-doe",
        },
    )

    assert stored == {"fullName": "Jane Doe", "publicIdentifier": "jane-doe"}
    assert json.loads(storage.files["profiles/jane-doe.json"]) == stored


def test_unicode_profile_round_trip_uses_slug_filename_and_payload_identity():
    storage = _MemoryStorage()
    store = LinkedInProfileStore(storage, "profiles")
    payload = {"publicIdentifier": "eloïse-casartelli", "fullName": "Eloïse"}
    original = deepcopy(payload)

    store.write("requested-handle", payload)

    assert set(storage.files) == {"profiles/eloïse-casartelli.json"}
    assert store.load_all() == {"eloïse-casartelli": payload}
    assert payload == original


def test_store_retains_identifier_when_cleaning_removes_fallback_url():
    store = LinkedInProfileStore(_MemoryStorage(), "profiles")
    result = store.write("old-handle", {"linkedinUrl": "https://linkedin.com/in/elo%C3%AFse/"})
    assert result == {"publicIdentifier": "eloïse"}
    assert store.load_all() == {"eloïse": result}


def test_store_rejects_filename_collision_without_overwriting():
    storage = _MemoryStorage()
    store = LinkedInProfileStore(storage, "profiles")
    store.write("one.two", {"publicIdentifier": "one.two"})
    before = deepcopy(storage.files)
    with pytest.raises(ValueError, match="collision"):
        store.write("one-two", {"publicIdentifier": "one-two"})
    assert storage.files == before


def test_store_reports_conflicting_snapshots_without_choosing_a_version():
    storage = _MemoryStorage({
        "profiles/old.json": json.dumps({"publicIdentifier": "current", "headline": "Old"}),
        "profiles/current.json": json.dumps({"publicIdentifier": "current", "headline": "New"}),
    })
    with pytest.raises(ValueError, match="Conflicting snapshots"):
        LinkedInProfileStore(storage, "profiles").load_all()


def test_store_ignores_unidentified_legacy_payload_rather_than_guessing_from_filename():
    storage = _MemoryStorage({"profiles/guess.json": '{"fullName":"Someone"}'})
    assert LinkedInProfileStore(storage, "profiles").load_all() == {}


def test_store_refuses_empty_slug():
    storage = _MemoryStorage()
    with pytest.raises(ValueError, match="Empty"):
        LinkedInProfileStore(storage, "profiles").write("🌍", {"publicIdentifier": "🌍"})
    assert storage.files == {}


def test_store_does_not_migrate_existing_ascii_filename_during_write():
    storage = _MemoryStorage({"profiles/eloise.json": '{"publicIdentifier":"éloïse"}'})
    before = deepcopy(storage.files)
    with pytest.raises(ValueError, match="migrate existing profiles first"):
        LinkedInProfileStore(storage, "profiles").write("éloïse", {"publicIdentifier": "éloïse"})
    assert storage.files == before


def test_store_detects_identity_hidden_under_an_old_requested_filename():
    storage = _MemoryStorage({"profiles/old-requested-handle.json": '{"publicIdentifier":"éloïse"}'})
    before = deepcopy(storage.files)
    with pytest.raises(ValueError, match="migrate existing profiles first"):
        LinkedInProfileStore(storage, "profiles").write("éloïse", {"publicIdentifier": "éloïse"})
    assert storage.files == before


def test_store_rejects_invalid_payload_id_instead_of_falling_back_to_requested_id():
    storage = _MemoryStorage()
    with pytest.raises(ValueError, match="Invalid publicIdentifier"):
        LinkedInProfileStore(storage, "profiles").write("valid-request", {"publicIdentifier": "../unsafe"})
    assert storage.files == {}


def test_distinct_jerome_profiles_round_trip_without_overwriting():
    storage = _MemoryStorage()
    store = LinkedInProfileStore(storage, "profiles")
    for identity, name in [("jérôme-exemple", "Jérôme Exemple"), ("jerome-exemple", "Jerome Exemple"),
                           ("김민수", "김민수"), ("name_under", "Name Under")]:
        store.write(identity, {"publicIdentifier": identity, "fullName": name})
    profiles = store.load_all()
    assert profiles["jérôme-exemple"]["fullName"] == "Jérôme Exemple"
    assert profiles["jerome-exemple"]["fullName"] == "Jerome Exemple"
    assert set(storage.files) == {f"profiles/{identity}.json" for identity in profiles}
