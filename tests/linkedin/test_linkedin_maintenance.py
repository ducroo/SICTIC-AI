import json
import pytest

from typer.testing import CliRunner

from lib.people.linkedin.journal import LinkedInRunJournal
from lib.people.linkedin.registry import LinkedInRegistry
from lib.storage import get_storage
from skills.linkedin_maintenance import __main__ as linkedin_cli
from skills.linkedin_maintenance.maintenance import import_profiles, retry_profiles


def test_import_uses_public_identifier_before_old_url_and_keeps_unicode(mock_env, tmp_path):
    registry = LinkedInRegistry(tmp_path / "registry.json")
    registry.upsert("eloïse", dataset="sictic-members", full_name="Eloïse", linkedin_id="eloïse")
    import_file = tmp_path / "profiles.json"
    import_file.write_text(json.dumps({
        "publicIdentifier": "eloïse", "url": "https://linkedin.com/in/old-handle/", "fullName": "Eloïse",
    }))
    assert import_profiles(str(import_file), registry=registry) == 1
    saved = json.loads(get_storage().read_text("storage/community/sictic-members/datasets/linkedin/eloïse.json"))
    assert saved["publicIdentifier"] == "eloïse"
    assert registry.load() == {}


@pytest.mark.parametrize("field", ["url", "query"])
def test_import_original_query_stores_canonical_profile_and_resolves_old_request(mock_env, tmp_path, field):
    registry = LinkedInRegistry(tmp_path / "registry.json")
    registry.upsert("eloïse-123abc", dataset="sictic-members", full_name="Eloïse", linkedin_id="eloïse-123abc")
    profile = {"publicIdentifier": "eloïse", "id": "ACoEloise", "fullName": "Eloïse",
               "originalQuery": {field: "https://linkedin.com/in/elo%C3%AFse-123abc/"}}
    import_file = tmp_path / "profiles.json"
    import_file.write_text(json.dumps(profile))
    assert import_profiles(str(import_file), registry=registry) == 1
    assert registry.load() == {}
    assert get_storage().exists("storage/community/sictic-members/datasets/linkedin/eloïse.json")
    assert not get_storage().exists("storage/community/sictic-members/datasets/linkedin/eloïse-123abc.json")
    assert LinkedInRunJournal(tmp_path / "linkedin_runs").alias_lookup() == {"eloïse-123abc": ["eloïse"]}


def test_import_uses_linkedin_id_for_cache_filename_not_registry_key(
    mock_env,
    tmp_path,
):
    registry = LinkedInRegistry(tmp_path / "linkedin-registry.json")
    registry.save(
        {
            "Patrick Schuler": {
                "datasets": ["sictic-members"],
                "full_name": "Patrick Schuler",
                "linkedin_id": "schulerp",
                "status": "open",
            }
        }
    )
    import_file = tmp_path / "profiles.json"
    import_file.write_text(
        json.dumps(
            {
                "publicIdentifier": "schulerp",
                "fullName": "Patrick Schuler",
            }
        ),
        encoding="utf-8",
    )

    count = import_profiles(
        str(import_file),
        registry=registry,
        storage=get_storage(),
    )

    assert count == 1
    assert get_storage().exists(
        "storage/community/sictic-members/datasets/linkedin/schulerp.json"
    )
    assert not get_storage().exists(
        "storage/community/sictic-members/datasets/linkedin/Patrick Schuler.json"
    )
    assert registry.load() == {}


def test_missing_cli_outputs_plain_linkedin_urls(monkeypatch):
    monkeypatch.setattr(
        linkedin_cli,
        "missing_profiles",
        lambda: [
            {
                "registry_key": "schulerp",
                "linkedin_id": "schulerp",
                "status": "open",
            },
            {
                "registry_key": "email:missing@example.com",
                "linkedin_id": "",
                "status": "not_found",
            },
            {
                "registry_key": "ralph-mogicato",
                "linkedin_id": "ralph-mogicato",
                "status": "failed",
            },
        ],
    )

    result = CliRunner().invoke(linkedin_cli.app, ["missing"])

    assert result.exit_code == 0
    assert result.output == (
        "https://www.linkedin.com/in/ralph-mogicato/\n"
        "https://www.linkedin.com/in/schulerp/\n"
    )


def test_generic_import_error_remains_actionable(mock_env, tmp_path):
    registry = LinkedInRegistry(tmp_path / "linkedin-registry.json")
    registry.upsert(
        "jane-doe",
        dataset="sictic-members",
        full_name="Jane Doe",
        linkedin_id="jane-doe",
        status="open",
    )
    import_file = tmp_path / "profiles.json"
    import_file.write_text(
        json.dumps(
            {
                "publicIdentifier": "jane-doe",
                "error": "subscription required",
            }
        ),
        encoding="utf-8",
    )

    assert import_profiles(str(import_file), registry=registry) == 0
    assert registry.load()["jane-doe"]["status"] == "failed"


def test_explicit_retry_resets_only_selected_failure_without_scraping(tmp_path):
    registry = LinkedInRegistry(tmp_path / "registry.json")
    for identity in ["jane", "other"]:
        registry.upsert(identity, dataset="one", full_name=identity, linkedin_id=identity, status="failed")
    registry.update(lambda entries: entries["jane"].update(
        attempt_count=3, submission_id="old-journal", next_retry_at=None,
    ))
    assert retry_profiles(["https://www.linkedin.com/in/jane/"], registry=registry) == 1
    entries = registry.load()
    assert entries["jane"]["status"] == "open"
    assert entries["jane"]["attempt_count"] == 0
    assert "submission_id" not in entries["jane"]
    assert entries["other"]["status"] == "failed"


def test_explicit_collection_retry_preserves_known_run(tmp_path):
    registry = LinkedInRegistry(tmp_path / "registry.json")
    registry.upsert("jane", dataset="one", full_name="Jane", linkedin_id="jane", status="known-run")
    registry.update(lambda entries: entries["jane"].update(collection_attempt_count=3, next_collection_at=None))
    assert retry_profiles(["jane"], registry=registry) == 1
    entry = registry.load()["jane"]
    assert entry["status"] == "known-run"
    assert entry["collection_attempt_count"] == 0


@pytest.mark.parametrize("other", ["unknown", "absent"])
def test_invalid_retry_selection_does_not_reset_any_requests(tmp_path, other):
    registry = LinkedInRegistry(tmp_path / "registry.json")
    registry.upsert("jane", dataset="one", full_name="Jane", linkedin_id="jane", status="failed")
    registry.upsert("absent", dataset="one", full_name="Absent", linkedin_id="absent", status="not_found")
    before = registry.load()
    with pytest.raises(ValueError):
        retry_profiles(["jane", other], registry=registry)
    assert registry.load() == before


def test_retry_cli_only_queues_selected_ids(monkeypatch):
    calls = []
    monkeypatch.setattr(linkedin_cli, "retry_profiles", lambda identities: calls.append(identities) or 2)
    result = CliRunner().invoke(linkedin_cli.app, ["retry", "--linkedin-ids", "jane,john"])
    assert result.exit_code == 0
    assert calls == [["jane", "john"]]
    assert "no scraping started" in result.output
