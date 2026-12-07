from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from lib.datasets.manifest import IngestionManifest
from lib.datasets.paths import dataset_location_for_domain
from lib.infrastructure import qdrant
from lib.insights import InsightFile
from lib.insights.paths import insight_manifest_path
from lib.storage import get_storage
from skills.dataset_maintenance import __main__ as cli
from skills.dataset_maintenance.migrations import build_migration_plan, apply_migration_plan


@pytest.fixture
def dossier(mock_env):
    storage = get_storage()
    location = dataset_location_for_domain("some-startup", "startups")
    storage.mkdir(location.raw_rel)
    return storage, location


def _write(storage, path, content="original content"):
    storage.write_text(path, content)
    storage.set_mtime(path, 1700000000)
    return path


def _plan(storage):
    return build_migration_plan(["skill_names"], storage=storage)


def test_inventory_and_apply_preserve_manual_content_identities_and_cache(dossier):
    storage, loc = dossier
    old = _write(storage, f"{loc.insights_rel}/persons-in-dataset-some-startup-manual.md")
    profile = _write(storage, f"{loc.insights_rel}/person-profile/jean-paul_gpt-gpt-6-luna.md")
    nested = _write(storage, f"{loc.insights_rel}/submission-ready/run-123/result.json", '{"skill":"submission-ready"}')
    revised = _write(storage, f"{loc.insights_rel}/team-profile-revised-some-startup-manual.md")
    unknown = _write(storage, f"{loc.insights_rel}/unknown-skill/keep-this-name.md")
    raw = _write(storage, f"{loc.raw_rel}/person-profile-not-an-insight.txt")
    manifest = insight_manifest_path(loc.slug)
    entry = {"model": "gpt-6-luna", "dataset_revisions": {loc.slug: "revision"},
             "config_sha256": "existing-hash"}
    storage.write_text(manifest, json.dumps({"version": 1, "entries": {profile: entry}}))
    plan = _plan(storage)
    assert storage.exists(old)  # Inventory has no application-data side effects.
    assert plan["summary"]["skill_names"]["renames"] == 4
    assert not plan["conflicts"]
    result = apply_migration_plan(plan, storage=storage)
    assert result["phase"] == "complete"
    assert InsightFile(loc.slug, "persons_in_dataset", "manual").content() == "original content"
    new_profile = profile.replace("/person-profile/", "/person_profile/")
    for old_path, new_path in [(old, old.replace("persons-in-dataset", "persons_in_dataset")),
                               (profile, new_profile),
                               (nested, nested.replace("/submission-ready/", "/submission_ready/")),
                               (revised, revised.replace("team-profile-revised", "team_profile_revised"))]:
        assert not storage.exists(old_path)
        assert storage.read_bytes(new_path) == storage.read_bytes(result["backups"][old_path])
        assert storage.mtime(new_path) == 1700000000
    assert storage.read_text(unknown) == storage.read_text(raw) == "original content"
    assert json.loads(storage.read_text(manifest))["entries"] == {new_profile: entry}
    assert not _plan(storage)["migrations"]["skill_names"]["renames"]
    assert Path(result["archive"], "result.json").exists()
    events = [json.loads(line) for line in Path(result["archive"], "progress.jsonl").read_text().splitlines()]
    assert events == result["completed"]
    assert result["verification"]["skill_names"]["renames"] == 0


def test_canonical_insights_and_hyphenated_identifiers_are_unchanged(dossier):
    storage, loc = dossier
    paths = [f"{loc.insights_rel}/person_profile/jean-paul-gpt-6-luna.md",
             f"{loc.insights_rel}/dd_checks-some-startup-manual.md",
             f"{loc.insights_rel}/person_profile/person-profile-jane-manual.md"]
    for path in paths:
        _write(storage, path)
    step = _plan(storage)["migrations"]["skill_names"]
    assert step["renames"] == step["manifests"] == []


@pytest.mark.parametrize("relative,canonical", [
    ("batch-audit/submission-ready-readiness-gpt-6-luna.json", "batch_audit/submission_ready-readiness-gpt-6-luna.json"),
    ("batch_audit/dd-checks-team-profile-gpt-6-luna.json", "batch_audit/dd_checks-team-profile-gpt-6-luna.json"),
    ("batch-audit/cla-review-contract-name-team-profile-gpt-6-luna.json", "batch_audit/cla_review-contract-name-team-profile-gpt-6-luna.json"),
    ("batch-audit-dd-checks-team-profile-gpt-6-luna.json", "batch_audit-dd_checks-team-profile-gpt-6-luna.json"),
])
def test_audit_calling_skill_prefixes_migrate_but_checklist_titles_are_preserved(dossier, relative, canonical):
    storage, loc = dossier
    source = _write(storage, f"{loc.insights_rel}/{relative}", '{"skill":"dd_checks"}')
    target = f"{loc.insights_rel}/{canonical}"
    untouched_directory = f"{loc.insights_rel}/batch_audit/empty-user-folder"
    if relative.startswith("batch_audit/"):
        storage.mkdir(untouched_directory)
    manifest = insight_manifest_path(loc.slug)
    storage.write_text(manifest, json.dumps({"version": 1, "entries": {source: {"model": "gpt-6-luna"}}}))
    result = apply_migration_plan(_plan(storage), storage=storage)
    assert result["phase"] == "complete"
    assert not storage.exists(source)
    assert storage.read_text(target) == '{"skill":"dd_checks"}'
    assert list(json.loads(storage.read_text(manifest))["entries"]) == [target]
    if relative.startswith("batch_audit/"):
        assert storage.is_dir(untouched_directory)
    assert not _plan(storage)["migrations"]["skill_names"]["pending"]


def test_different_target_content_blocks_entire_plan(dossier):
    storage, loc = dossier
    source = _write(storage, f"{loc.insights_rel}/person-profile/jane-manual.md", "manual source")
    target = _write(storage, source.replace("person-profile", "person_profile"), "different target")
    plan = _plan(storage)
    assert plan["conflicts"]
    with pytest.raises(ValueError, match="conflicts"):
        apply_migration_plan(plan, storage=storage)
    assert storage.read_text(source) == "manual source"
    assert storage.read_text(target) == "different target"


def test_identical_duplicate_keeps_canonical_target_and_backs_up_source(dossier):
    storage, loc = dossier
    source = _write(storage, f"{loc.insights_rel}/person-profile/jane-manual.md")
    target = _write(storage, source.replace("person-profile", "person_profile"))
    storage.set_mtime(target, 1800000000)
    plan = _plan(storage)
    assert plan["summary"]["skill_names"]["identical_duplicates"] == 1
    result = apply_migration_plan(plan, storage=storage)
    assert storage.mtime(target) == 1800000000
    assert source in result["backups"]
    assert not storage.exists(source)


@pytest.mark.parametrize("change", ["content", "mtime", "new_source", "new_target", "edited_plan"])
def test_stale_or_modified_plan_is_rejected_before_renames(dossier, change):
    storage, loc = dossier
    source = _write(storage, f"{loc.insights_rel}/person-profile/jane-manual.md")
    plan = _plan(storage)
    if change == "content":
        storage.write_text(source, "changed")
    elif change == "mtime":
        storage.set_mtime(source, 1800000000)
    elif change == "new_source":
        _write(storage, f"{loc.insights_rel}/person-profile/john-manual.md")
    elif change == "new_target":
        _write(storage, source.replace("person-profile", "person_profile"))
    else:
        plan["migrations"]["skill_names"]["renames"][0]["target"] = f"{loc.raw_rel}/wrong.md"
    with pytest.raises(ValueError, match="stale or changed"):
        apply_migration_plan(plan, storage=storage)
    assert storage.exists(source)


def test_conflicting_freshness_metadata_blocks_even_identical_artifacts(dossier):
    storage, loc = dossier
    source = _write(storage, f"{loc.insights_rel}/person-profile/jane-gpt-6-luna.md")
    target = _write(storage, source.replace("person-profile", "person_profile"))
    storage.write_text(insight_manifest_path(loc.slug), json.dumps({"version": 1,
                       "entries": {source: {"config_sha256": "one"}, target: {"config_sha256": "two"}}}))
    assert any(c["reason"] == "Conflicting freshness entries" for c in _plan(storage)["conflicts"])


def test_invalid_manifest_is_a_conflict_not_silently_discarded(dossier):
    storage, loc = dossier
    _write(storage, insight_manifest_path(loc.slug), "broken json")
    assert _plan(storage)["conflicts"]


def test_symlink_sources_are_conflicts(dossier, tmp_path):
    storage, loc = dossier
    outside = tmp_path / "outside.md"
    outside.write_text("private")
    path = Path(storage.local_path(f"{loc.insights_rel}/dd-checks-some-startup-manual.md"))
    path.parent.mkdir(parents=True)
    path.symlink_to(outside)
    assert "symlinks" in _plan(storage)["conflicts"][0]["reason"]


def test_symlink_directories_are_reported_instead_of_silently_skipped(dossier, tmp_path):
    storage, loc = dossier
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "jane-manual.md").write_text("private")
    path = Path(storage.local_path(f"{loc.insights_rel}/person-profile"))
    path.parent.mkdir(parents=True)
    path.symlink_to(outside, target_is_directory=True)
    assert "symlinks" in _plan(storage)["conflicts"][0]["reason"]


def test_inventory_ignores_files_at_dataset_root_but_warns_about_unknown_directories(dossier):
    storage, _loc = dossier
    storage.write_text("storage/startups/.DS_Store", "metadata")
    storage.mkdir("storage/startups/incomplete-startup")
    warnings = _plan(storage)["migrations"]["skill_names"]["warnings"]
    assert warnings == [{"dataset": "incomplete-startup", "reason": "Not a discoverable dataset"}]


def test_apply_failure_is_journalled_with_recoverable_backups(dossier, monkeypatch):
    storage, loc = dossier
    source = _write(storage, f"{loc.insights_rel}/person-profile/jane-manual.md")
    plan = _plan(storage)
    monkeypatch.setattr("skills.dataset_maintenance.migrations.skill_names.os.rename",
                        lambda *_a: (_ for _ in ()).throw(OSError("disk error")))
    with pytest.raises(OSError, match="disk error"):
        apply_migration_plan(plan, storage=storage)
    journals = list(Path(storage.local_path("cache/dataset_migrations/runs")).glob("*/result.json"))
    result = json.loads(journals[0].read_text())
    assert result["phase"] == "failed"
    assert storage.read_text(result["backups"][source]) == "original content"
    assert storage.exists(source)


def _info(size=4, sparse=False):
    return SimpleNamespace(config=SimpleNamespace(params=SimpleNamespace(
        vectors=SimpleNamespace(size=size), sparse_vectors={"bm25": {}} if sparse else {})),
        payload_schema={})


class FakeClient:
    def __init__(self, collections):
        self.collections = collections
        self.deleted = []

    def get_collections(self):
        return SimpleNamespace(collections=[SimpleNamespace(name=n) for n in self.collections])

    def get_collection(self, name):
        return self.collections[name]

    def count(self, _name, **_kw):
        return SimpleNamespace(count=5)

    def create_collection(self, *, collection_name, vectors_config, **_kw):
        self.collections[collection_name] = _info(vectors_config.size, sparse=True)

    def create_payload_index(self, *, collection_name, field_name, **_kw):
        self.collections[collection_name].payload_schema[field_name] = {}

    def delete_collection(self, name):
        self.deleted.append(name)
        del self.collections[name]


def test_qdrant_inventory_is_read_only_apply_reuses_adapter_and_preserves_parsing(dossier, monkeypatch):
    storage, loc = dossier
    model = "ollama/test-embedding:8b"
    legacy = qdrant.QdrantAdapter.legacy_collection_for(loc.slug, model)
    client = FakeClient({legacy: _info(), "unrelated-app": _info()})
    monkeypatch.setattr(qdrant, "QdrantClient", lambda **_kw: client)
    admin = qdrant.QdrantAdmin()
    manifest = IngestionManifest(storage, loc.parsed_rel)
    manifest.documents = {"deck.pdf": {"parsed_sha256": "parsed", "indexed_parsed_sha256": "old",
                                       "indexed_embedding_model": model}}
    manifest.indexed_dataset_revision = "old-revision"
    manifest.save()
    plan = build_migration_plan(["qdrant_layout"], storage=storage, admin=admin)
    assert client.deleted == []
    assert plan["summary"]["qdrant_layout"]["legacy_collections"] == 1
    # Explicit migration must still work after the process's automatic check ran.
    monkeypatch.setattr(qdrant, "_checked_layouts", {qdrant.slugify(model)})
    result = apply_migration_plan(plan, storage=storage, admin=admin)
    assert client.deleted == [legacy]
    assert "unrelated-app" in client.collections
    assert qdrant.QdrantAdapter.collection_for("", model) in client.collections
    state = IngestionManifest.load(storage, loc.parsed_rel)
    assert state.indexed_dataset_revision == ""
    assert state.documents == {"deck.pdf": {"parsed_sha256": "parsed"}}
    assert manifest.path in result["backups"]
    assert build_migration_plan(["qdrant_layout"], storage=storage, admin=admin)["summary"]["qdrant_layout"]["legacy_collections"] == 0


def test_qdrant_unavailable_is_incomplete_inventory_but_file_only_still_works(dossier, monkeypatch):
    storage, _loc = dossier
    admin = SimpleNamespace(list_collections=lambda: (_ for _ in ()).throw(ConnectionError("offline")))
    plan = build_migration_plan(storage=storage, admin=admin)
    assert plan["conflicts"][0]["migration"] == "qdrant_layout"
    assert not _plan(storage)["conflicts"]


def test_qdrant_dimension_conflict_blocks_apply(dossier):
    storage, loc = dossier
    model = "ollama/test-embedding:8b"
    legacy = qdrant.QdrantAdapter.legacy_collection_for(loc.slug, model)
    shared = qdrant.QdrantAdapter.collection_for("", model)
    client = FakeClient({legacy: _info(4), shared: _info(8, sparse=True)})
    admin = SimpleNamespace(client=client, list_collections=lambda: list(client.collections))
    plan = build_migration_plan(["qdrant_layout"], storage=storage, admin=admin)
    assert "dimensions" in plan["conflicts"][0]["reason"]
    with pytest.raises(ValueError, match="conflicts"):
        apply_migration_plan(plan, storage=storage, admin=admin)
    assert client.deleted == []


def test_cli_preview_saved_apply_and_validation(dossier, tmp_path):
    storage, loc = dossier
    _write(storage, f"{loc.insights_rel}/dd-checks-some-startup-manual.md")
    runner = CliRunner()
    plan = tmp_path / "inventory.json"
    preview = runner.invoke(cli.app, ["migrate", "--only", "skill_names", "--plan", str(plan)])
    assert preview.exit_code == 0, preview.output
    assert json.loads(preview.output)["result"] is None
    applied = runner.invoke(cli.app, ["migrate", "--apply", "--plan", str(plan)])
    assert applied.exit_code == 0, applied.output
    assert json.loads(applied.output)["result"]["phase"] == "complete"
    assert runner.invoke(cli.app, ["migrate", "--apply"]).exit_code != 0
    assert runner.invoke(cli.app, ["migrate", "--only", "unknown"]).exit_code != 0
    assert runner.invoke(cli.app, ["migrate", "--only", "skill_names", "--plan",
                                   str(storage.local_path(f"{loc.insights_rel}/inventory.json"))]).exit_code != 0


def test_cli_conflict_exit_is_unsuccessful_and_reports_plan(dossier, tmp_path):
    storage, loc = dossier
    source = _write(storage, f"{loc.insights_rel}/person-profile/jane-manual.md")
    _write(storage, source.replace("person-profile", "person_profile"), "different")
    plan = tmp_path / "conflicts.json"
    result = CliRunner().invoke(cli.app, ["migrate", "--only", "skill_names", "--plan", str(plan)])
    assert result.exit_code == 2
    assert plan.exists()
    assert json.loads(result.output)["conflicts"]
