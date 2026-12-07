import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from lib.people.linkedin.migration import build_migration_plan, apply_migration_plan
from lib.people.linkedin.registry import LinkedInRegistry
from lib.storage import LocalStorage
from skills.linkedin_maintenance import __main__ as cli


RAW = "storage/startups/acme/datasets"
INSIGHTS = "storage/startups/acme/insights"


@pytest.fixture
def migration(mock_env, tmp_path):
    storage = LocalStorage(tmp_path / "source")
    storage.mkdir("storage")
    archive = LocalStorage(tmp_path / "archive")
    registry = LinkedInRegistry(tmp_path / "registry.json")
    return storage, archive, registry


def profile(storage, filename, *, identity="éloïse", mtime=100, headline="Profile"):
    storage.write_text(filename, json.dumps({"publicIdentifier": identity, "headline": headline}))
    storage.set_mtime(filename, mtime)


def apply(plan, migration):
    storage, archive, registry = migration
    return apply_migration_plan(plan, storage=storage, archive_storage=archive, registry=registry)


def test_recursive_preview_and_apply_rename_related_files_and_remove_only_generated_insights(migration):
    storage, archive, _ = migration
    old = f"{RAW}/linkedin/nested/eloise.json"
    target = f"{RAW}/linkedin/nested/éloïse.json"
    profile(storage, old)
    profile(storage, "storage/tmp/linkedin/eloise.json")
    track = f"{RAW}/track-record/eloise.md"
    storage.write_text(track, "Manual track record")
    generated = f"{INSIGHTS}/person_profile/eloise-qwen3-8b.md"
    manual = f"{INSIGHTS}/person_profile/eloise-manual.md"
    other = f"{INSIGHTS}/person_profile/eloise-other-qwen3-8b.md"
    contents_only = f"{INSIGHTS}/team_profile-acme-qwen3-8b.md"
    other_dataset = "storage/startups/elsewhere/datasets/track-record/eloise.md"
    for path in [generated, manual, other, contents_only, other_dataset]:
        storage.write_text(path, "Mentions éloïse")
    before = {f"storage/{p}": storage.read_bytes(f"storage/{p}")
              for p, _ in storage.list_with_mtime("storage", recursive=True)}

    plan = build_migration_plan(storage=storage)

    assert {p: storage.read_bytes(p) for p in before} == before
    assert not plan["conflicts"]
    assert plan["summary"]["profile_writes"] == 2
    assert plan["summary"]["related_renames"] == 1
    assert plan["summary"]["generated_insights_removed"] == 1
    assert [item["path"] for item in plan["manual_insights"]] == [manual]
    result = apply(plan, migration)
    assert result["phase"] == "complete"
    assert storage.read_bytes(target) == before[old]
    assert storage.mtime(target) == 100
    assert not storage.exists(old)
    assert not storage.exists(track)
    assert storage.read_text(f"{RAW}/track-record/éloïse.md") == "Manual track record"
    assert storage.exists("storage/tmp/linkedin/éloïse.json")
    assert not storage.exists(generated)
    for path in [manual, other, contents_only, other_dataset]:
        assert storage.read_bytes(path) == before[path]
    for original, backup in result["backups"].items():
        assert archive.read_bytes(backup) == before[original]
    repeated = build_migration_plan(storage=storage)
    assert repeated["writes"] == repeated["removals"] == []


@pytest.mark.parametrize("old_mtime,new_mtime,expected", [(200, 100, "Incoming"), (100, 200, "Existing")])
def test_duplicate_selection_uses_modification_time_and_preserves_winner(migration, old_mtime, new_mtime, expected):
    storage, _, _ = migration
    old, target = f"{RAW}/linkedin/old-handle.json", f"{RAW}/linkedin/éloïse.json"
    profile(storage, old, mtime=old_mtime, headline="Incoming")
    profile(storage, target, mtime=new_mtime, headline="Existing")
    plan = build_migration_plan(storage=storage)
    apply(plan, migration)
    assert json.loads(storage.read_text(target))["headline"] == expected
    assert storage.mtime(target) == max(old_mtime, new_mtime)
    assert not storage.exists(old)


def test_already_correct_profile_is_untouched_and_does_not_invalidate_insights(migration):
    storage, _, _ = migration
    profile(storage, f"{RAW}/linkedin/éloïse.json")
    insight = f"{INSIGHTS}/person_profile/éloïse-qwen3-8b.md"
    storage.write_text(insight, "Keep")
    plan = build_migration_plan(storage=storage)
    assert plan["writes"] == plan["removals"] == []


def test_different_public_identifiers_are_not_merged_by_newest_time(migration):
    storage, _, _ = migration
    profile(storage, f"{RAW}/linkedin/clement.json", identity="clement", mtime=100)
    profile(storage, f"{RAW}/linkedin/clément.json", identity="clément", mtime=200)
    plan = build_migration_plan(storage=storage)
    assert plan["conflicts"] == []
    assert plan["writes"] == plan["removals"] == []
    assert len(storage.list(f"{RAW}/linkedin")) == 2


def test_real_filename_collisions_still_block_migration(migration):
    storage, _, _ = migration
    profile(storage, f"{RAW}/linkedin/one.json", identity="one.two", mtime=100)
    profile(storage, f"{RAW}/linkedin/two.json", identity="one-two", mtime=200)
    plan = build_migration_plan(storage=storage)
    assert plan["conflicts"][0]["identifiers"] == ["one-two", "one.two"]
    with pytest.raises(ValueError, match="conflicts"):
        apply(plan, migration)
    assert len(storage.list(f"{RAW}/linkedin")) == 2


def test_equal_newest_times_with_different_contents_are_reported(migration):
    storage, _, _ = migration
    profile(storage, f"{RAW}/linkedin/eloise.json", headline="One")
    profile(storage, f"{RAW}/linkedin/éloïse.json", headline="Two")
    plan = build_migration_plan(storage=storage)
    assert "equal newest" in plan["conflicts"][0]["reason"]


def test_equal_identical_snapshots_keep_canonical_file(migration):
    storage, _, _ = migration
    profile(storage, f"{RAW}/linkedin/eloise.json")
    profile(storage, f"{RAW}/linkedin/éloïse.json")
    plan = build_migration_plan(storage=storage)
    assert plan["writes"] == []
    assert len(plan["removals"]) == 1
    apply(plan, migration)
    assert storage.list(f"{RAW}/linkedin") == ["éloïse.json"]


def test_related_destination_with_different_content_blocks_all_changes(migration):
    storage, _, _ = migration
    old = f"{RAW}/linkedin/eloise.json"
    profile(storage, old)
    storage.write_text(f"{RAW}/track-record/eloise.md", "Old manual text")
    storage.write_text(f"{RAW}/track-record/éloïse.md", "Different manual text")
    plan = build_migration_plan(storage=storage)
    assert any("Related target" in item["reason"] for item in plan["conflicts"])
    with pytest.raises(ValueError, match="conflicts"):
        apply(plan, migration)
    assert storage.exists(old)


def test_related_identical_target_is_preserved(migration):
    storage, _, _ = migration
    profile(storage, f"{RAW}/linkedin/eloise.json")
    for name in ["éloïse", "eloise"]:
        storage.write_text(f"{RAW}/track-record/{name}.md", "Same")
    apply(build_migration_plan(storage=storage), migration)
    assert storage.read_text(f"{RAW}/track-record/éloïse.md") == "Same"
    assert not storage.exists(f"{RAW}/track-record/eloise.md")


@pytest.mark.parametrize("change", ["content", "mtime", "new_profile", "new_insight"])
def test_saved_plan_is_rejected_after_relevant_files_change(migration, change):
    storage, archive, _ = migration
    old = f"{RAW}/linkedin/eloise.json"
    profile(storage, old)
    plan = build_migration_plan(storage=storage)
    if change == "content":
        profile(storage, old, headline="Changed")
    elif change == "mtime":
        storage.set_mtime(old, 999)
    elif change == "new_profile":
        profile(storage, f"{RAW}/linkedin/another.json", identity="another")
    else:
        storage.write_text(f"{INSIGHTS}/person_profile/eloise-qwen3-8b.md", "New")
    with pytest.raises(ValueError, match="stale"):
        apply(plan, migration)
    assert storage.exists(old)
    assert not archive.exists("cache/linkedin_profile_migration/runs")


def test_batch_exports_and_unidentified_records_are_reported_without_renaming(migration):
    storage, _, _ = migration
    storage.write_text(f"{RAW}/linkedin/batch.json", '[{"publicIdentifier":"one"}]')
    storage.write_text(f"{RAW}/linkedin/unknown.json", '{"fullName":"Unknown"}')
    plan = build_migration_plan(storage=storage)
    assert len(plan["skipped"]) == 2
    assert not plan["writes"] and not plan["removals"]


def test_empty_slug_is_a_conflict(migration):
    storage, _, _ = migration
    profile(storage, f"{RAW}/linkedin/person.json", identity="🌍")
    assert build_migration_plan(storage=storage)["conflicts"][0]["reason"] == "Empty filename stem"


def test_case_only_rename_preserves_canonical_file(migration):
    storage, _, _ = migration
    profile(storage, f"{RAW}/linkedin/ÉLOÏSE.json")
    apply(build_migration_plan(storage=storage), migration)
    assert storage.list(f"{RAW}/linkedin") == ["éloïse.json"]


def test_backup_failure_leaves_active_files_untouched(migration, monkeypatch):
    storage, archive, _ = migration
    old = f"{RAW}/linkedin/eloise.json"
    profile(storage, old)
    plan = build_migration_plan(storage=storage)
    monkeypatch.setattr(archive, "write_bytes", lambda *_: (_ for _ in ()).throw(OSError("Disk full")))
    with pytest.raises(OSError, match="Disk full"):
        apply(plan, migration)
    assert storage.exists(old)
    assert not storage.exists(f"{RAW}/linkedin/éloïse.json")


def test_changed_or_edited_plan_cannot_inject_an_unrelated_removal(migration):
    storage, _, _ = migration
    profile(storage, f"{RAW}/linkedin/eloise.json")
    plan = build_migration_plan(storage=storage)
    plan["removals"].append({"path": "../unrelated", "replacement": None, "reason": "injected"})
    with pytest.raises(ValueError, match="stale"):
        apply(plan, migration)


def test_cli_defaults_to_saved_preview_and_requires_explicit_plan_for_apply(migration, tmp_path):
    storage, _, _ = migration
    old = f"{RAW}/linkedin/eloise.json"
    profile(storage, old)
    output = tmp_path / "plan.json"
    runner = CliRunner()
    result = runner.invoke(cli.app, ["migrate", "--root", str(storage.base), "--plan", str(output)])
    assert result.exit_code == 0, result.output
    assert json.loads(output.read_text())["summary"]["profile_writes"] == 1
    assert storage.exists(old)
    assert runner.invoke(cli.app, ["migrate", "--apply"]).exit_code == 2


def test_cli_reports_conflicts_in_preview_with_nonzero_exit(migration, tmp_path):
    storage, _, _ = migration
    profile(storage, f"{RAW}/linkedin/a.json", identity="éloïse", headline="A")
    profile(storage, f"{RAW}/linkedin/b.json", identity="éloïse", headline="B")
    result = CliRunner().invoke(cli.app, ["migrate", "--root", str(storage.base), "--plan", str(tmp_path / "plan.json")])
    assert result.exit_code == 2
    assert json.loads(result.output)["summary"]["conflicts"] == 1


def test_cli_applies_only_a_saved_reviewed_plan_to_the_selected_root(migration, tmp_path):
    storage, _, _ = migration
    old = f"{RAW}/linkedin/eloise.json"
    profile(storage, old)
    output = tmp_path / "preview.json"
    runner = CliRunner()
    common = ["migrate", "--root", str(storage.base), "--plan", str(output)]
    assert runner.invoke(cli.app, common).exit_code == 0
    result = runner.invoke(cli.app, [*common, "--apply"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["result"]["phase"] == "complete"
    assert not storage.exists(old)
    assert storage.exists(f"{RAW}/linkedin/éloïse.json")


def test_failed_write_records_error_and_retains_originals_and_backups(migration, monkeypatch):
    storage, archive, _ = migration
    old = f"{RAW}/linkedin/eloise.json"
    profile(storage, old)
    plan = build_migration_plan(storage=storage)
    monkeypatch.setattr(storage, "write_bytes", lambda *_: (_ for _ in ()).throw(OSError("Write failed")))
    with pytest.raises(OSError, match="Write failed"):
        apply(plan, migration)
    journals = [name for name, _ in archive.list_with_mtime("cache", recursive=True) if name.endswith("result.json")]
    result = json.loads(archive.read_text(f"cache/{journals[0]}"))
    assert result["phase"] == "failed"
    assert archive.read_bytes(result["backups"][old]) == storage.read_bytes(old)


def test_backups_cannot_be_created_inside_the_active_tree(migration):
    storage, _, registry = migration
    profile(storage, f"{RAW}/linkedin/eloise.json")
    plan = build_migration_plan(storage=storage)
    with pytest.raises(ValueError, match="outside active storage"):
        apply_migration_plan(plan, storage=storage, archive_storage=LocalStorage(storage.base / "storage" / "audit"), registry=registry)


def test_profile_symlink_is_reported_without_following_it(migration, tmp_path):
    storage, _, _ = migration
    external = tmp_path / "outside.json"
    external.write_text('{"publicIdentifier":"éloïse"}')
    storage.mkdir(f"{RAW}/linkedin")
    storage.local_path(f"{RAW}/linkedin/eloise.json").symlink_to(external)
    plan = build_migration_plan(storage=storage)
    assert len(plan["skipped"]) == 1
    assert not plan["writes"] and not plan["removals"]
