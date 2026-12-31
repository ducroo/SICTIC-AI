from __future__ import annotations

import json
import pytest

from lib.insights import INSUFFICIENT_CONTEXT, InsightFile, strip_model_tag
from lib.insights.discovery import discover_insights
from lib.storage import get_storage
from lib.datasets.paths import dataset_location_for_domain
from lib.datasets.manifest import IngestionManifest
from lib.datasets.state import activate_dataset


def _create_indexed_dataset(name: str, domain: str, revision: str):
    storage = get_storage()
    location = dataset_location_for_domain(name, domain)
    storage.mkdir(location.raw_rel)
    manifest = IngestionManifest(storage, location.parsed_rel)
    manifest.indexed_dataset_revision = revision
    manifest.save()
    return location


def test_paths_match_existing_convention(mock_env):
    _create_indexed_dataset("testco", "startups", "revision")

    insight = InsightFile(
        "testco",
        "startup_profile",
        "ollama/gemma4:31b-nvfp4",
    )

    assert insight.directory == "storage/startups/testco/insights"
    assert insight.filename == "startup_profile-testco-gemma4-31b-nvfp4.md"
    assert insight.path == (
        "storage/startups/testco/insights/"
        "startup_profile-testco-gemma4-31b-nvfp4.md"
    )


def test_insufficient_context_helper_supports_mixed_results(mock_env):
    _create_indexed_dataset("sampleco", "startups", "revision")
    insufficient = InsightFile("sampleco", "startup_profile", "model-a")
    valid = InsightFile("sampleco", "startup_traction", "model-a")
    insufficient.save(INSUFFICIENT_CONTEXT)
    valid.save("# Traction\n\nCustomer evidence.")

    results = [insufficient, valid]

    assert [item.has_insufficient_context() for item in results] == [True, False]


def test_strip_model_tag_recognizes_manual_insight(mock_env):
    assert strip_model_tag("persons_in_dataset-sampleco-manual.md") == (
        "persons_in_dataset-sampleco"
    )


def test_json_extension_uses_existing_naming_and_freshness(mock_env):
    _create_indexed_dataset("sampleco", "startups", "revision")
    insight = InsightFile(
        "sampleco",
        "dd_checks",
        "ollama/qwen3:8b",
        identifier="Legal Due Diligence",
        extension="json",
        config_key="structured checklist",
    )

    insight.save('{"status": "Fine"}')

    assert insight.filename == "dd_checks-legal-due-diligence-qwen3-8b.json"
    assert insight.content() == '{"status": "Fine"}'
    assert insight.is_reusable() is True


def test_find_with_any_selection_respects_json_extension(mock_env, monkeypatch):
    monkeypatch.setenv("RANKED_LLMS", "ollama/new-model")
    _create_indexed_dataset("sampleco", "startups", "revision")
    generated = InsightFile(
        "sampleco",
        "dd_checks",
        "ollama/old-model",
        identifier="Legal",
        extension="json",
        config_key="prompt",
    )
    generated.save("{}")

    requested = InsightFile(
        "sampleco",
        "dd_checks",
        "ollama/new-model",
        identifier="Legal",
        extension="json",
        config_key="prompt",
    )

    assert requested.find(selection="any").path == generated.path


def test_rejects_invalid_insight_extension(mock_env):
    with pytest.raises(ValueError, match="Invalid insight extension"):
        InsightFile("sampleco", "dd_checks", "model", extension="../json")


def test_find_with_reusable_selection_uses_ranked_model(mock_env, monkeypatch):
    monkeypatch.setenv("RANKED_LLMS", "ollama/qwen3:8b,ollama/gpt-5.4-mini")
    location = _create_indexed_dataset("sampleco", "startups", "revision-1")
    generated = InsightFile(
        "sampleco",
        "person_profile",
        "ollama/gpt-5.4-mini",
        identifier="Jane Doe",
        subdir=True,
        config_key="queryinstructions",
    )

    generated.save("profile")

    requested = InsightFile(
        "sampleco",
        "person_profile",
        "ollama/qwen3:8b",
        identifier="Jane Doe",
        subdir=True,
        config_key="queryinstructions",
    )
    reusable = requested.find(selection="reusable")

    assert reusable is not None
    assert reusable.content() == "profile"

    manifest_path = (
        f"{location.parsed_root}/{location.slug}/insights/"
        ".insight-manifest.json"
    )
    manifest = json.loads(get_storage().read_text(manifest_path))
    assert generated.path in manifest["entries"]


def test_reusable_selection_accepts_legacy_prompt_sha256_manifest(
    mock_env,
    monkeypatch,
):
    monkeypatch.setenv("RANKED_LLMS", "ollama/qwen3:8b")
    location = _create_indexed_dataset("sampleco", "startups", "revision-1")
    insight = InsightFile(
        "sampleco",
        "startup_profile",
        "ollama/qwen3:8b",
        config_key="legacy configuration",
    )
    insight.save("profile")

    manifest_path = (
        f"{location.parsed_root}/{location.slug}/insights/"
        ".insight-manifest.json"
    )
    storage = get_storage()
    manifest = json.loads(storage.read_text(manifest_path))
    entry = manifest["entries"][insight.path]
    entry["prompt_sha256"] = entry.pop("config_sha256")
    storage.write_text(manifest_path, json.dumps(manifest))

    assert insight.find(selection="reusable") is not None


def test_reusable_selection_rejects_changed_dataset_or_config(
    mock_env,
    monkeypatch,
):
    monkeypatch.setenv("RANKED_LLMS", "ollama/qwen3:8b")
    location = _create_indexed_dataset("sampleco", "startups", "revision-1")
    insight = InsightFile(
        "sampleco",
        "startup_profile",
        "ollama/qwen3:8b",
        config_key="old configuration",
    )
    insight.save("profile")

    changed_config = InsightFile(
        "sampleco",
        "startup_profile",
        "ollama/qwen3:8b",
        config_key="new configuration",
    )
    assert changed_config.find(selection="reusable") is None

    manifest = IngestionManifest.load(get_storage(), location.parsed_rel)
    manifest.indexed_dataset_revision = "revision-2"
    manifest.save()
    assert insight.find(selection="reusable") is None


def test_manual_is_always_reusable_and_preferred(mock_env, monkeypatch):
    monkeypatch.setenv("RANKED_LLMS", "ollama/qwen3:8b")
    _create_indexed_dataset("sampleco", "startups", "revision")
    manual = InsightFile(
        "sampleco",
        "person_profile",
        "manual",
        identifier="Jane Doe",
        subdir=True,
    )
    manual.save("manual profile")

    requested = InsightFile(
        "sampleco",
        "person_profile",
        "ollama/qwen3:8b",
        identifier="Jane Doe",
        subdir=True,
        config_key="changed",
    )

    assert requested.find(selection="reusable").path == manual.path
    assert requested.find(selection="any").path == manual.path


def test_find_rejects_unknown_selection(mock_env):
    insight = InsightFile("sampleco", "startup_profile", "manual")

    with pytest.raises(ValueError, match="Unsupported insight selection"):
        insight.find(selection="unknown")


def test_find_all_selects_one_version_for_each_logical_insight(
    mock_env,
    monkeypatch,
):
    monkeypatch.setenv(
        "RANKED_LLMS",
        "ollama/gpt-5.4-mini,ollama/qwen3:8b",
    )
    storage = get_storage()
    _create_indexed_dataset("sampleco", "startups", "revision")
    storage.write_text(
        "storage/startups/sampleco/insights/person_profile/"
        "jasmine-kent-gpt-5-4-mini.md",
        "generated jasmine",
    )
    storage.write_text(
        "storage/startups/sampleco/insights/person_profile/"
        "jasmine-kent-manual.md",
        "manual jasmine",
    )
    storage.write_text(
        "storage/startups/sampleco/insights/person_profile/"
        "uli-muster-qwen3-8b.md",
        "generated urs",
    )
    storage.write_text(
        "storage/startups/sampleco/insights/person_profile/"
        "ada-lovelace-claude-3-7.md",
        "fallback ada",
    )

    insights = InsightFile.find_all(
        skill="person_profile",
        datasets=["sampleco"],
        selection="any",
    )

    assert [insight.identifier for insight in insights] == [
        "ada-lovelace",
        "jasmine-kent",
        "uli-muster",
    ]
    assert [insight.model for insight in insights] == [
        "claude-3-7",
        "manual",
        "ollama/qwen3:8b",
    ]


def test_find_all_supports_root_insights(mock_env, monkeypatch):
    monkeypatch.setenv("RANKED_LLMS", "ollama/gpt-5.4-mini")
    storage = get_storage()
    _create_indexed_dataset("sampleco", "startups", "revision")
    storage.write_text(
        "storage/startups/sampleco/insights/"
        "startup_profile-sampleco-manual.md",
        "manual startup",
    )

    insights = InsightFile.find_all(
        skill="startup_profile",
        datasets=["sampleco"],
        selection="any",
    )

    assert len(insights) == 1
    assert insights[0].identifier == "sampleco"
    assert insights[0].subdir is False
    assert insights[0].model == "manual"


def test_find_all_preserves_json_run_directories(mock_env, monkeypatch):
    monkeypatch.setenv("RANKED_LLMS", "ollama/gpt-5.4-mini")
    storage = get_storage()
    _create_indexed_dataset("sampleco", "startups", "revision")
    for run_id in ("20260730T221500Z", "20260731T081500Z"):
        storage.write_text(
            "storage/startups/sampleco/insights/submission_ready/"
            f"{run_id}/checklist-gpt-5-4-mini.json",
            "{}",
        )

    insights = InsightFile.find_all(
        skill="submission_ready",
        datasets=["sampleco"],
        selection="any",
    )

    assert len(insights) == 2
    assert all(insight.extension == "json" for insight in insights)
    assert [insight.dataset_relative_path for insight in insights] == [
        "insights/submission_ready/20260730T221500Z/"
        "checklist-gpt-5-4-mini.json",
        "insights/submission_ready/20260731T081500Z/"
        "checklist-gpt-5-4-mini.json",
    ]


def test_find_all_keeps_same_identifier_separate_across_datasets(
    mock_env,
    monkeypatch,
):
    monkeypatch.setenv("RANKED_LLMS", "ollama/gpt-5.4-mini")
    storage = get_storage()
    for dataset in ("sampleco", "samplelabs"):
        _create_indexed_dataset(dataset, "startups", f"{dataset}-revision")
        activate_dataset(dataset)
        storage.write_text(
            f"storage/startups/{dataset}/insights/person_profile/"
            "jane-doe-gpt-5-4-mini.md",
            dataset,
        )

    insights = InsightFile.find_all(
        skill="person_profile",
        datasets=None,
        selection="any",
    )

    assert [(insight.dataset, insight.identifier) for insight in insights] == [
        ("sampleco", "jane-doe"),
        ("samplelabs", "jane-doe"),
    ]


def test_find_all_returns_empty_list_when_nothing_matches(mock_env):
    _create_indexed_dataset("sampleco", "startups", "revision")

    assert InsightFile.find_all(
        skill="startup_profile",
        datasets=["sampleco"],
        selection="any",
    ) == []


def test_find_all_rejects_reusable_selection(mock_env):
    with pytest.raises(
        NotImplementedError,
        match="expected source_datasets and config_key",
    ):
        InsightFile.find_all(
            skill="startup_profile",
            datasets=None,
            selection="reusable",
        )


def test_candidate_discovery_depends_only_on_skill_path(mock_env):
    storage = get_storage()
    _create_indexed_dataset("sampleco", "startups", "revision")
    candidate = (
        "storage/startups/sampleco/insights/person_profile/"
        "jane-doe-entirely-unknown-model.md"
    )
    storage.write_text(candidate, "profile")
    storage.write_text(
        "storage/startups/sampleco/insights/investor_profile/"
        "jane-doe-manual.md",
        "investor",
    )

    candidates = discover_insights(
        "person_profile",
        datasets=["sampleco"],
    )

    assert [item.path for item in candidates] == [candidate]


def test_save_prunes_missing_manifest_entries(mock_env):
    location = _create_indexed_dataset("sampleco", "startups", "revision")
    first = InsightFile(
        "sampleco",
        "startup_profile",
        "model-one",
        config_key="prompt",
    )
    first.save("first")
    get_storage().remove(first.path)

    second = InsightFile(
        "sampleco",
        "startup_profile",
        "model-two",
        config_key="prompt",
    )
    second.save("second")

    manifest_path = (
        f"{location.parsed_root}/{location.slug}/insights/"
        ".insight-manifest.json"
    )
    entries = json.loads(get_storage().read_text(manifest_path))["entries"]
    assert first.path not in entries
    assert second.path in entries


def test_save_without_dataset_revision_keeps_output_non_reusable(mock_env):
    storage = get_storage()
    location = dataset_location_for_domain("sampleco", "startups")
    storage.mkdir(location.raw_rel)
    insight = InsightFile(
        "sampleco",
        "startup_profile",
        "ollama/qwen3:8b",
        config_key="prompt",
    )

    insight.save("profile")

    assert insight.content() == "profile"
    assert insight.find(selection="reusable") is None
    assert not storage.exists(
        f"{location.parsed_root}/{location.slug}/insights/"
        ".insight-manifest.json"
    )


def test_save_same_content_preserves_output_mtime(mock_env):
    storage = get_storage()
    _create_indexed_dataset("sampleco", "startups", "revision")
    insight = InsightFile(
        "sampleco",
        "startup_profile",
        "ollama/qwen3:8b",
        config_key="prompt",
    )
    storage.write_text(insight.path, "profile")
    storage.set_mtime(insight.path, 123)

    insight.save("profile")

    assert storage.mtime(insight.path) == 123


def test_insight_file_supports_timestamped_run_directory(mock_env):
    _create_indexed_dataset("sampleco", "startups", "revision")
    insight = InsightFile(
        "sampleco",
        "submission_ready",
        "ollama/test_model:1b",
        identifier="checklist",
        subdir=True,
        run_id="20260730T221500Z",
    )

    assert insight.path == (
        "storage/startups/sampleco/insights/submission_ready/"
        "20260730T221500Z/checklist-test_model-1b.md"
    )


def test_timestamped_insight_can_be_reused_for_exact_model(mock_env):
    _create_indexed_dataset("sampleco", "startups", "revision")
    insight = InsightFile(
        "sampleco",
        "submission_ready",
        "ollama/test_model:1b",
        identifier="checklist",
        subdir=True,
        run_id="20260730T221500Z",
        config_key="checklist prompt",
    )
    insight.save("checklist")

    assert insight.is_reusable() is True
    changed_config = InsightFile(
        "sampleco",
        "submission_ready",
        "ollama/test_model:1b",
        identifier="checklist",
        subdir=True,
        run_id="20260730T221500Z",
        config_key="changed configuration",
    )
    assert changed_config.is_reusable() is False


@pytest.mark.parametrize("mode", ["indexed", "unindexed", "manual"])
@pytest.mark.parametrize("identical_content", [False, True])
def test_refreshed_tracks_successful_save_not_content_change(mock_env, mode, identical_content):
    if mode == "indexed":
        _create_indexed_dataset("sampleco", "startups", "revision")
    else:
        location = dataset_location_for_domain("sampleco", "startups")
        get_storage().mkdir(location.raw_rel)
    model = "manual" if mode == "manual" else "ollama/qwen3:8b"
    insight = InsightFile("sampleco", "startup_profile", model, config_key="prompt")
    assert insight.refreshed is False
    if identical_content:
        get_storage().write_text(insight.path, "profile")
        get_storage().set_mtime(insight.path, 123)
    insight.save("profile")
    assert insight.refreshed is True
    if identical_content:
        assert get_storage().mtime(insight.path) == 123
    assert InsightFile("sampleco", "startup_profile", model).refreshed is False


@pytest.mark.parametrize("model", ["manual", "ollama/qwen3:8b"])
def test_selected_insights_are_not_marked_refreshed(mock_env, monkeypatch, model):
    monkeypatch.setenv("RANKED_LLMS", "ollama/qwen3:8b")
    _create_indexed_dataset("sampleco", "startups", "revision")
    saved = InsightFile("sampleco", "startup_profile", model, config_key="prompt")
    saved.save("profile")
    assert saved.refreshed is True
    for selection in ("any", "reusable"):
        selected = saved.find(selection=selection)
        assert selected is not None and selected.path == saved.path
        assert selected.refreshed is False
    selected = InsightFile.find_all(skill="startup_profile", datasets=["sampleco"], selection="any")
    assert len(selected) == 1
    assert selected[0].refreshed is False
    assert saved.refreshed is True
    entry = saved._load_manifest()["entries"].get(saved.path, {})
    assert "refreshed" not in entry


@pytest.mark.parametrize("failure", ["write_if_changed", "save_insight_entry"])
@pytest.mark.parametrize("previous_save", [False, True])
def test_failed_save_does_not_set_refreshed_or_erase_previous_success(mock_env, monkeypatch, failure, previous_save):
    _create_indexed_dataset("sampleco", "startups", "revision")
    insight = InsightFile("sampleco", "startup_profile", "ollama/qwen3:8b")
    if previous_save:
        insight.save("original")

    def fail(*args, **kwargs):
        raise OSError("storage failure")

    monkeypatch.setattr(f"lib.insights.file.{failure}", fail)
    with pytest.raises(OSError, match="storage failure"):
        insight.save("updated")
    assert insight.refreshed is previous_save


def test_manual_selection_ignores_generated_versions(mock_env, monkeypatch):
    monkeypatch.setenv("RANKED_LLMS", "ollama/new-model")
    _create_indexed_dataset("sampleco", "startups", "revision")
    generated = InsightFile("sampleco", "startup_profile", "ollama/new-model", config_key="prompt")
    generated.save("generated")
    assert generated.find(selection="reusable") is not None
    assert generated.find(selection="manual") is None

    InsightFile("sampleco", "startup_profile", "manual").save("by hand")
    assert generated.find(selection="manual").content() == "by hand"
