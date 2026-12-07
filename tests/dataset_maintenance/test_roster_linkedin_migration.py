import pytest

from lib.datasets.paths import dataset_location_for_domain
from lib.insights.paths import insight_manifest_path
from lib.people.discovery import _parse_manual_persons_table
from lib.storage import get_storage
from skills.dataset_maintenance.migrations import build_migration_plan, apply_migration_plan


@pytest.fixture
def roster(mock_env):
    storage = get_storage()
    location = dataset_location_for_domain("acme", "startups")
    storage.mkdir(location.raw_rel)
    path = f"{location.insights_rel}/persons_in_dataset-acme-manual.md"
    return storage, location, path


def _inventory(storage):
    return build_migration_plan(["roster_linkedin_ids"], storage=storage)


def test_saved_migration_changes_only_id_cells_and_preserves_manual_content(roster):
    storage, loc, path = roster
    original = ("# Hand-edited notes: leave elo%C3%AFse in prose\r\n\r\n"
                "| full-name | linkedin-id | email-addresses | Notes |\r\n"
                "|---|---|---|---|\r\n"
                "| Eglė |  egl%c4%97-pavyzd%c5%bei%c5%abt%c4%97-phd-123456ab   | egle@example.com | a \\| b |\r\n"
                "| Eloïse | [Profile](https://linkedin.com/in/elo%C3%AFse/?x=1) | eloise@example.com | keep |\r\n"
                "| No ID | | no-id@example.com | keep |\r\n")
    expected = original.replace("  egl%c4%97-pavyzd%c5%bei%c5%abt%c4%97-phd-123456ab   ", "  eglė-pavyzdžiūtė-phd-123456ab   ").replace(
        "[Profile](https://linkedin.com/in/elo%C3%AFse/?x=1)", "eloïse")
    storage.write_bytes(path, original.encode())
    storage.set_mtime(path, 1700000000)
    metadata_path = insight_manifest_path(loc.slug)
    metadata = '{"version":1,"entries":{"keep":{"config_sha256":"unchanged"}}}'
    storage.write_text(metadata_path, metadata)
    plan = _inventory(storage)
    assert plan["summary"]["roster_linkedin_ids"]["id_cells_to_normalize"] == 2
    assert storage.read_bytes(path) == original.encode()
    result = apply_migration_plan(plan, storage=storage)
    assert result["phase"] == "complete"
    assert storage.read_bytes(path) == expected.encode()
    assert _parse_manual_persons_table(expected) == _parse_manual_persons_table(original)
    assert storage.mtime(path) == 1700000000
    assert storage.read_bytes(result["backups"][path]) == original.encode()
    assert storage.read_text(metadata_path) == metadata
    assert not _inventory(storage)["migrations"]["roster_linkedin_ids"]["pending"]


def test_generated_and_superseded_rosters_are_normalized_but_other_insights_are_not(roster):
    storage, loc, _path = roster
    table = "| full-name | linkedin-id |\n|---|---|\n| Eglė | egl%C4%97 |\n"
    paths = [f"{loc.insights_rel}/persons_in_dataset-acme-gpt-5.md",
             f"{loc.insights_rel}/persons_in_dataset-acme-gpt-6.md"]
    for path in paths:
        storage.write_text(path, table)
    other = f"{loc.insights_rel}/person_profile/jane-manual.md"
    storage.write_text(other, table)
    result = apply_migration_plan(_inventory(storage), storage=storage)
    assert len(result["backups"]) == 2
    assert all("| eglė |" in storage.read_text(path) for path in paths)
    assert storage.read_text(other) == table


def test_suspicious_and_distinct_identities_are_preserved_for_review(roster):
    storage, _loc, path = roster
    table = ("| full-name | linkedin-id |\n|---|---|\n"
             "| Jérôme | j%C3%A9r%C3%B4me-exemple |\n| Jerome | jerome-exemple |\n"
             "| Corrupted | andrã©-renfer |\n| Suspect | %e2%96%abadrien |\n"
             "| Lost accents | eloise-casartelli |\n")
    storage.write_text(path, table)
    plan = _inventory(storage)
    step = plan["migrations"]["roster_linkedin_ids"]
    assert len(step["warnings"]) == 2
    assert len(step["updates"][0]["changes"]) == 2
    result = apply_migration_plan(plan, storage=storage)
    assert result["phase"] == "complete"
    assert storage.read_text(path) == table.replace("j%C3%A9r%C3%B4me-exemple", "jérôme-exemple").replace("%e2%96%abadrien", "▫adrien")
    assert result["verification"]["roster_linkedin_ids"]["warnings"] == 2


@pytest.mark.parametrize("change", ["edit", "new_roster", "edited_plan"])
def test_stale_roster_plan_is_rejected_before_content_changes(roster, change):
    storage, loc, path = roster
    table = "| full-name | linkedin-id |\n|---|---|\n| Eglė | egl%C4%97 |\n"
    storage.write_text(path, table)
    plan = _inventory(storage)
    if change == "edit":
        storage.write_text(path, table+"\nNew manual note")
    elif change == "new_roster":
        storage.write_text(f"{loc.insights_rel}/persons_in_dataset-acme-gpt-6.md", table)
    else:
        plan["migrations"]["roster_linkedin_ids"]["updates"][0]["content"] = "wrong"
    before = storage.read_text(path)
    with pytest.raises(ValueError, match="stale or changed"):
        apply_migration_plan(plan, storage=storage)
    assert storage.read_text(path) == before


def test_legacy_skill_paths_require_separate_naming_migration_first(roster):
    storage, loc, _path = roster
    old = f"{loc.insights_rel}/persons-in-dataset-acme-manual.md"
    table = "| full-name | linkedin-id |\n|---|---|\n| Eglė | egl%C4%97 |\n"
    storage.write_text(old, table)
    plan = build_migration_plan(["skill_names", "roster_linkedin_ids"], storage=storage)
    assert any("Run skill_names" in c["reason"] for c in plan["conflicts"])
    with pytest.raises(ValueError, match="conflicts"):
        apply_migration_plan(plan, storage=storage)
    assert storage.read_text(old) == table
    apply_migration_plan(build_migration_plan(["skill_names"], storage=storage), storage=storage)
    result = apply_migration_plan(_inventory(storage), storage=storage)
    assert result["phase"] == "complete"


def test_invalid_roster_blocks_migration(roster):
    storage, _loc, path = roster
    storage.write_text(path, "No person table")
    assert _inventory(storage)["conflicts"]


def test_invalid_or_nested_escapes_are_not_repeatedly_decoded(roster):
    storage, _loc, path = roster
    table = "| full-name | linkedin-id |\n|---|---|\n| Bad | foo%2Fbar |\n| Nested | elo%25C3%25AFse |\n"
    storage.write_text(path, table)
    plan = _inventory(storage)
    step = plan["migrations"]["roster_linkedin_ids"]
    assert step["pending"] == 0
    assert len(step["warnings"]) == 2
    assert not plan["conflicts"]
