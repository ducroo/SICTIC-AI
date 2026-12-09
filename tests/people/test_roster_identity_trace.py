"""Opt-in diagnostic replay of a dataset's full roster identity path.

Requires SICTIC_ROSTER_IDENTITY_TRACE=1, SICTIC_ROSTER_IDENTITY_TRACE_INPUT and
SICTIC_ROSTER_IDENTITY_TRACE_OUTPUT. The input metadata.json supplies dataset,
roster_path, person_name, old_linkedin_id and expected_linkedin_id.
Reads operational parsed/source evidence;
uses frozen search/retrieval results and startup context, an isolated registry,
no ingestion or scraping, and captures saves outside the operational dossier.
Three independent model responses use the configured provider.
"""

from copy import deepcopy
from dataclasses import asdict
import importlib
import json
import os
from pathlib import Path
import time

from dotenv import dotenv_values
import pytest

from lib.datasets.models import Chunk
from lib.insights import InsightFile
from lib.people.discovery import _parse_manual_persons_table
from lib.people.linkedin.service import LinkedInResolver
from lib.storage import reset_storage_singleton, get_storage
from lib.datasets.paths import dataset_location
from lib.datasets.source import snapshot_source_files


ROOT = Path(__file__).resolve().parents[2]


def _json_default(value):
    return value.model_dump(mode="json") if hasattr(value, "model_dump") else str(value)


def _identity(person):
    return {
        "full_name": person.full_name,
        "linkedin_id": person.linkedin_id,
        "profile_publicIdentifier": person.linkedin_profile.get("publicIdentifier"),
        "source_documents": list(dict.fromkeys(c.document_name for c in person.mentions)),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("repeat", [1, 2, 3])
async def test_trace_identity_from_model_to_roster(repeat, monkeypatch):
    if os.getenv("SICTIC_ROSTER_IDENTITY_TRACE") != "1":
        pytest.skip("opt-in live roster identity trace")
    source = Path(os.environ["SICTIC_ROSTER_IDENTITY_TRACE_INPUT"])
    output = Path(os.environ["SICTIC_ROSTER_IDENTITY_TRACE_OUTPUT"]) / f"repeat-{repeat}"
    output.mkdir(parents=True, exist_ok=False)
    settings = dotenv_values(ROOT / ".env")
    for key in ("REPO_PATH", "LOCAL_STORAGE_PATH", "LOCAL_DATA_PATH", "RANKED_LLMS", "LLM_MODEL", "LLM_BASE_URL", "LLM_API_KEY", "OPENAI_API_KEY", "EMBEDDING_MODEL", "EMBEDDING_BASE_URL", "EMBEDDING_API_KEY", "RERANK_MODEL", "RERANK_BASE_URL", "RERANK_API_KEY", "OLLAMA_HOST", "OLLAMA_CONTEXT_LENGTH", "OLLAMA_CONTEXT_LENGTH_MAX", "APIFY_KEY"):
        if settings.get(key) is not None:
            monkeypatch.setenv(key, settings[key])
    reset_storage_singleton()
    storage = get_storage()
    metadata = json.loads((source / "metadata.json").read_text())
    location = dataset_location(metadata["dataset"])
    dataset = location.slug
    person_name = metadata["person_name"].casefold()
    expected_id = metadata["expected_linkedin_id"]
    known_ids = {metadata["old_linkedin_id"], expected_id}
    before = [(s.filename, s.sha256) for s in snapshot_source_files(storage, location.raw_rel)]
    original_roster = metadata["roster_path"]
    roster_before = storage.read_text(original_roster)
    registry_path = output / "registry.json"
    registry_path.write_text((source / "registry.json").read_text())
    monkeypatch.setattr("lib.people.linkedin.registry.default_registry_path", lambda: registry_path)
    monkeypatch.setattr(LinkedInResolver, "_process_outstanding_profiles", lambda *a, **kw: None)
    workflow = importlib.import_module("skills.persons_in_dataset.persons_in_dataset")
    reconciliation = importlib.import_module("skills.persons_in_dataset.reconciliation")
    from lib.infrastructure.ai_text_generation import generation, measurements
    trace = {"repeat": repeat, "model": os.environ["LLM_MODEL"], "raw_requests": [], "raw_responses": [], "enrichment": []}

    async def no_ingestion(*args, **kwargs):
        return []

    monkeypatch.setattr(workflow, "sync_datasets", no_ingestion)
    async def frozen_retrieval(*args, **kwargs):
        return [Chunk(**c) for c in json.loads((source / "retrieved-team-chunks.json").read_text())]

    monkeypatch.setattr(workflow, "dataset_search", frozen_retrieval)
    search_results = json.loads((source / "search-results.json").read_text())
    monkeypatch.setattr("lib.infrastructure.web_search.WebSearchAdapter.search", lambda self, query, num_results=10: deepcopy(search_results[:num_results]))
    startup = InsightFile(dataset, "startup_profile", "manual").find(selection="any")
    assert startup is not None
    context = (source / "startup-context.md").read_text()
    original_content = InsightFile.content

    def content(self):
        if self.dataset == dataset and self.skill == "startup_profile":
            return context
        return original_content(self)

    async def frozen_startup(_dataset):
        return [startup]

    monkeypatch.setattr(InsightFile, "content", content)
    monkeypatch.setattr(workflow, "startup_profile", frozen_startup)
    original_find = InsightFile.find

    def find(self, *, selection):
        if self.dataset == dataset and self.skill == "persons_in_dataset" and selection == "reusable":
            return None
        return original_find(self, selection=selection)

    monkeypatch.setattr(InsightFile, "find", find)

    def capture_save(self, body):
        assert self.dataset == dataset and self.skill == "persons_in_dataset", "Unexpected artifact write during replay"
        (output / "roster.md").write_text(body)
        trace["saved_people"] = [_identity(p) for p in _parse_manual_persons_table(body)]

    monkeypatch.setattr(InsightFile, "save", capture_save)
    original_request = generation._request_text_waiting_out_rate_limits

    async def record_request(**kwargs):
        index = len(trace["raw_requests"]) + 1
        trace["raw_requests"].append({"output_type": kwargs.get("output_type"), "attempt": kwargs.get("attempt")})
        (output / f"request-{index}.txt").write_text(kwargs["prompt"])
        result = await original_request(**kwargs)
        trace["raw_responses"].append(result)
        (output / f"response-{index}.txt").write_text(result)
        return result

    monkeypatch.setattr(generation, "_request_text_waiting_out_rate_limits", record_request)
    original_generate = reconciliation.generate_json

    async def record_generation(*args, **kwargs):
        result = await original_generate(*args, **kwargs)
        trace["accepted_json"] = deepcopy(result)
        return result

    monkeypatch.setattr(reconciliation, "generate_json", record_generation)
    original_enrich = reconciliation._enrich_person

    def record_enrich(person, candidates):
        result = original_enrich(person, candidates)
        trace["enrichment"].append({"before": _identity(person), "after": _identity(result)})
        return result

    monkeypatch.setattr(reconciliation, "_enrich_person", record_enrich)
    original_reconcile = workflow.reconcile_people

    async def record_reconcile(people, chunks, *, resolve_linkedin_id=None, **kwargs):
        trace["candidates"] = [_identity(p) for p in people]
        (output / "evidence.json").write_text(json.dumps({"people": [asdict(p) for p in people], "team_chunks": [c.model_dump(mode="json") for c in chunks], **kwargs}, ensure_ascii=False, indent=2, default=_json_default))
        result = await original_reconcile(people, chunks, resolve_linkedin_id=resolve_linkedin_id, **kwargs)
        trace["consolidated_people"] = [_identity(p) for p in result]
        return result

    monkeypatch.setattr(workflow, "reconcile_people", record_reconcile)
    monkeypatch.setattr(generation, "measurements_enabled", lambda: True)
    monkeypatch.setattr(measurements, "measurements_enabled", lambda: True)
    monkeypatch.setattr(measurements, "MEASUREMENT_FILE", output / "usage.jsonl")
    started = time.monotonic()
    try:
        await workflow.persons_in_dataset(dataset)
        accepted = trace["accepted_json"]
        returned = accepted["persons"]
        trace["returned_target"] = [p for p in returned if p["full_name"].casefold() == person_name or p["linkedin_id"] in known_ids]
        trace["saved_target"] = [p for p in trace["saved_people"] if p["full_name"].casefold() == person_name or p["linkedin_id"] in known_ids]
        for item in trace["enrichment"]:
            if item["before"]["linkedin_id"]:
                assert item["before"]["linkedin_id"] == item["after"]["linkedin_id"], "Consolidation overwrote explicit model ID"
        assert any(p["linkedin_id"] == expected_id for p in trace["saved_target"]), "The full replay still selected the outdated handle; inspect the trace"
    finally:
        trace["seconds"] = round(time.monotonic() - started, 3)
        trace["sources_unchanged"] = before == [(s.filename, s.sha256) for s in snapshot_source_files(storage, location.raw_rel)]
        trace["operational_roster_unchanged"] = roster_before == storage.read_text(original_roster)
        (output / "trace.json").write_text(json.dumps(trace, ensure_ascii=False, indent=2, default=_json_default) + "\n")
        reset_storage_singleton()
        assert trace["sources_unchanged"] and trace["operational_roster_unchanged"]
