"""A forced refresh that fails or is stopped never leaves new and old files side by side for good."""
from __future__ import annotations

import importlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from lib.datasets.manifest import IngestionManifest
from lib.datasets.paths import dataset_location, dataset_location_for_domain
from lib.insights import InsightFile
from lib.insights.held import save_when_finished
from lib.storage import get_storage

MODEL = "ollama/test_model:1b"
FALLBACK = "ollama/fallback_model:1b"


@pytest.fixture
def dataset(mock_env, monkeypatch):
    monkeypatch.setenv("RANKED_LLMS", MODEL)
    location = dataset_location_for_domain("acme", "startups")
    storage = get_storage()
    storage.mkdir(location.raw_rel)
    manifest = IngestionManifest(storage, location.parsed_rel)
    manifest.indexed_dataset_revision = "revision-1"
    manifest.save()
    return "acme"


def _insights(dataset):
    storage, root = get_storage(), dataset_location(dataset).insights_rel
    return {path: storage.read_text(f"{root}/{path}") for path, _ in storage.list_with_mtime(root, recursive=True)}


def _audit(version, name):
    """Save an audit as batch_audit does, and return it."""
    insight = InsightFile("acme", "batch_audit", MODEL, identifier=name, subdir=True, extension="json")
    insight.save(json.dumps({"version": version}))
    return insight


def _stop_at_file(monkeypatch, number):
    """Stop the process, as far as the code can tell, before it writes the file with this number."""
    file_module = importlib.import_module("lib.insights.file")
    write, written = file_module.write_if_changed, []

    def stop(storage, path, content):
        if len(written) == number - 1:
            raise KeyboardInterrupt
        written.append(path)
        write(storage, path, content)

    monkeypatch.setattr(file_module, "write_if_changed", stop)


def test_files_not_reached_before_a_stop_are_generated_again(dataset, monkeypatch):
    audit = InsightFile(dataset, "audit", MODEL)
    report = InsightFile(dataset, "report", MODEL)
    other = InsightFile(dataset, "other", MODEL)
    for insight in (audit, report, other):
        insight.save("old")

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        _stop_at_file(patch, 2)
        with save_when_finished():
            audit.save("new")
            report.save("new")

    assert (audit.content(), report.content()) == ("new", "old")
    assert audit.find(selection="reusable") is not None
    assert report.find(selection="reusable") is None
    assert other.find(selection="reusable") is not None


@pytest.mark.parametrize(("refreshed", "older"), [(MODEL, FALLBACK), (FALLBACK, MODEL)])
def test_a_stop_leaves_no_older_version_of_another_model_reusable(dataset, monkeypatch, refreshed, older):
    monkeypatch.setenv("RANKED_LLMS", f"{MODEL},{FALLBACK}")
    for model in (refreshed, older):
        for skill in ("audit", "report"):
            InsightFile(dataset, skill, model).save("old")

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        _stop_at_file(patch, 2)
        with save_when_finished():
            InsightFile(dataset, "audit", refreshed).save("new")
            InsightFile(dataset, "report", refreshed).save("new")

    assert InsightFile(dataset, "audit", MODEL).find(selection="reusable").content() == "new"
    assert InsightFile(dataset, "report", MODEL).find(selection="reusable") is None


@pytest.fixture
def sha_review(dataset, monkeypatch):
    module = importlib.import_module("skills.sha_review.sha_review")
    runs = SimpleNamespace(version="old")

    async def audits(*_args, **_kwargs):
        for name in ("first", "second"):
            _audit(runs.version, name)
        return []

    identification = {"document_match": "High", "concerns": [], "selection_reason": "Fixture."}
    monkeypatch.setattr(module, "ensure_startup_dataset", AsyncMock(return_value=SimpleNamespace(dataset_slug=dataset)))
    monkeypatch.setattr(module, "sync_datasets", AsyncMock())
    monkeypatch.setattr(module, "_identify_sha", AsyncMock(return_value=("sha.pdf.md", "# SHA", identification)))
    monkeypatch.setattr(module, "_rank_templates", AsyncMock(return_value=("light", [{"rationale_for_rank": "Fixture."}])))
    monkeypatch.setattr(module, "_run_audits", audits)
    monkeypatch.setattr(module, "generate_markdown", AsyncMock(side_effect=lambda _prompt: f"{runs.version} summary"))
    runs.module = module
    return runs


@pytest.mark.asyncio
async def test_failed_forced_sha_review_changes_no_file(dataset, sha_review, monkeypatch):
    await sha_review.module.sha_review(dataset)
    before = _insights(dataset)

    sha_review.version = "new"
    monkeypatch.setattr(sha_review.module, "generate_markdown", AsyncMock(side_effect=TimeoutError("model timed out")))
    with pytest.raises(TimeoutError):
        await sha_review.module.sha_review(dataset, force_refresh=True)

    assert _insights(dataset) == before


@pytest.mark.asyncio
async def test_normal_run_repairs_a_forced_sha_review_stopped_while_saving(dataset, sha_review, monkeypatch):
    await sha_review.module.sha_review(dataset)

    sha_review.version = "new"
    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        _stop_at_file(patch, 3)
        await sha_review.module.sha_review(dataset, force_refresh=True)

    [report] = await sha_review.module.sha_review(dataset)
    assert "new summary" in report.content()


@pytest.mark.asyncio
async def test_normal_run_repairs_a_stopped_sha_review_despite_a_fallback_report(dataset, sha_review, monkeypatch):
    for model in (FALLBACK, MODEL):
        monkeypatch.setenv("RANKED_LLMS", model)
        monkeypatch.setenv("LLM_MODEL", model)
        await sha_review.module.sha_review(dataset)
    monkeypatch.setenv("RANKED_LLMS", f"{MODEL},{FALLBACK}")

    sha_review.version = "new"
    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        _stop_at_file(patch, 2)
        await sha_review.module.sha_review(dataset, force_refresh=True)

    [report] = await sha_review.module.sha_review(dataset)
    assert "new summary" in report.content()


@pytest.mark.asyncio
async def test_failed_forced_dd_pipeline_changes_no_file(dataset, monkeypatch):
    module = importlib.import_module("skills.dd_checks.dd_checks")
    runs = SimpleNamespace(version="old")

    async def chapters(*_args, **_kwargs):
        return [module.ChapterAudit(section="## Chapter", audit=_audit(runs.version, "chapter"))]

    monkeypatch.setattr(module, "sync_dd_dataset", AsyncMock())
    monkeypatch.setattr(module, "find_industry_type", AsyncMock(return_value="software"))
    monkeypatch.setattr(module, "chapter_by_chapter", chapters)
    monkeypatch.setattr(module, "top_findings_section", lambda *_args: "Findings")
    await module.assess_dd_dataset(dataset)
    before = _insights(dataset)

    runs.version = "new"

    def fail(*_args):
        raise ValueError("no findings")

    monkeypatch.setattr(module, "top_findings_section", fail)
    with pytest.raises(ValueError, match="no findings"):
        await module.assess_dd_dataset(dataset, force_refresh=True)

    assert _insights(dataset) == before
