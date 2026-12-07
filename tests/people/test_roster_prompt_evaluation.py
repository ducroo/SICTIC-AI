"""Opt-in live old/new roster-prompt evaluation using frozen evidence.

SICTIC_DISCOVERY_PROVIDER_EVALUATION=1 enables configured provider calls.
SICTIC_ROSTER_PROMPT_EVALUATION_OUTPUT must name an empty/new report directory.
SICTIC_ROSTER_PROMPT_EVALUATION_FIXTURE optionally selects frozen real evidence;
the bundled default contains synthetic cases only.
Uses production reconciliation and roster serialization; never acquires sources,
opens the operational registry, or saves operational insight artifacts.
"""

from copy import deepcopy
import json
import os
from pathlib import Path
import time

from dotenv import dotenv_values
import pytest

from lib.datasets.models import Chunk
from lib.infrastructure.ai_text_generation import Review
from lib.people.discovery import _render_manual_persons_table
from lib.people.markdown import markdown_table_to_person_objects
from lib.people.model import Person
from skills.persons_in_dataset import reconciliation


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(os.getenv("SICTIC_ROSTER_PROMPT_EVALUATION_FIXTURE", str(ROOT / "tests/fixtures/roster_prompt_evaluation.json")))
CASE_IDS = [case["id"] for case in json.loads(FIXTURE.read_text())["cases"]]


def _problems(rows, expected):
    problems = []
    for target in expected["people"]:
        matches = [row for row in rows if row["full_name"].casefold() == target["full_name"].casefold()]
        if sum(p["full_name"].casefold() == target["full_name"].casefold() for p in expected["people"]) > 1:
            matches = [row for row in matches if row["linkedin_id"] == target["linkedin_id"]]
        if len(matches) != 1:
            problems.append(f"{target['full_name']!r}: expected one row, got {len(matches)}")
            continue
        row = matches[0]
        if row["linkedin_id"] != target["linkedin_id"]:
            problems.append(f"{target['full_name']!r}: expected ID {target['linkedin_id']!r}, got {row['linkedin_id']!r}")
        if set(row["email_addresses"]) != set(target["email_addresses"]):
            problems.append(f"{target['full_name']!r}: unexpected email addresses {row['email_addresses']!r}")
    if expected.get("exact_people"):
        allowed = {row["full_name"].casefold() for row in expected["people"]}
        extras = [row["full_name"] for row in rows if row["full_name"].casefold() not in allowed]
        if extras:
            problems.append(f"Unexpected people: {extras!r}")
    forbidden = set(expected.get("forbidden_ids", []))
    for row in rows:
        if row["linkedin_id"] in forbidden:
            problems.append(f"Forbidden ID: {row['linkedin_id']!r}")
    return problems


@pytest.mark.asyncio
@pytest.mark.parametrize("case_id", CASE_IDS)
@pytest.mark.parametrize("repeat", range(1, 6))
@pytest.mark.parametrize("variant", ["old", "new"])
async def test_roster_prompt_against_frozen_evidence(case_id, repeat, variant, monkeypatch):
    if os.getenv("SICTIC_DISCOVERY_PROVIDER_EVALUATION") != "1":
        pytest.skip("opt-in paid roster prompt evaluation")
    output = Path(os.environ["SICTIC_ROSTER_PROMPT_EVALUATION_OUTPUT"])
    output.mkdir(parents=True, exist_ok=True)
    result_path = output / f"{case_id}-{variant}-{repeat}.json"
    assert not result_path.exists(), "Use a new output directory to preserve previous evaluations"
    settings = dotenv_values(ROOT / ".env")
    for key in ("LLM_MODEL", "LLM_BASE_URL", "LLM_API_KEY", "OPENAI_API_KEY", "OLLAMA_CONTEXT_LENGTH", "OLLAMA_CONTEXT_LENGTH_MAX"):
        if settings.get(key) is not None:
            monkeypatch.setenv(key, settings[key])
    fixture = json.loads(FIXTURE.read_text())
    case = next(row for row in fixture["cases"] if row["id"] == case_id)
    assert not _problems(case["expected"]["people"], case["expected"]), "Inconsistent ground truth"
    config = json.loads((ROOT / "config/persons_in_dataset/discovery.json").read_text())
    if variant == "old":
        config["instructions"] = fixture["old_instructions"]
        baseline = json.loads((ROOT / "tests/fixtures/roster_prompt_evaluation.json").read_text())
        config["response_schema"] = deepcopy(fixture.get("old_response_schema", baseline["old_response_schema"]))
    people = [Person(**{**row, "mentions": [Chunk(**c) for c in row.get("mentions", [])]}) for row in case["people"]]
    chunks = [Chunk(**chunk) for chunk in case["team_chunks"]]
    prompt, _ = reconciliation._prepare_prompt(people, chunks, startup_context=case["startup_context"], company_names=[case["company"]], config=config)
    (output / f"{case_id}-{variant}-{repeat}-prompt.txt").write_text(prompt)
    from lib.infrastructure.ai_text_generation import generation, measurements
    monkeypatch.setattr(generation, "measurements_enabled", lambda: True)
    monkeypatch.setattr(measurements, "measurements_enabled", lambda: True)
    monkeypatch.setattr(measurements, "MEASUREMENT_FILE", output / "usage.jsonl")
    original_request = generation._request_text_waiting_out_rate_limits
    original_generate = reconciliation.generate_json
    responses = []
    accepted_json = []

    async def record_request(**kwargs):
        response = await original_request(**kwargs)
        responses.append(response)
        return response

    async def record_generation(*args, **kwargs):
        if variant == "old":
            # Replay the frozen two-list baseline with its original schema;
            # normalize only at the evaluation boundary for today's consumer.
            reviewer = kwargs.get("reviewer")
            if reviewer is not None:
                def review_baseline(result):
                    normalized = {"persons": result["existing_persons"] + result["additional_persons"]}
                    review = reviewer(normalized)
                    return Review(result, review.problems)
                kwargs["reviewer"] = review_baseline
        result = await original_generate(*args, **kwargs)
        accepted_json.append(deepcopy(result))
        if variant == "old":
            return {"persons": result["existing_persons"] + result["additional_persons"]}
        return result

    monkeypatch.setattr(generation, "_request_text_waiting_out_rate_limits", record_request)
    monkeypatch.setattr(reconciliation, "generate_json", record_generation)
    started = time.monotonic()
    rows = []
    error = None
    problems = []
    try:
        accepted = await reconciliation.reconcile_people(people, chunks, startup_context=case["startup_context"], company_names=[case["company"]], config=config)
        rendered = _render_manual_persons_table(case["company"], accepted)
        (output / f"{case_id}-{variant}-{repeat}-roster.md").write_text(rendered)
        rows = [{"full_name": p.full_name, "linkedin_id": p.linkedin_id, "email_addresses": p.email_addresses} for p in markdown_table_to_person_objects(rendered, tag="roster_prompt_evaluation")]
        problems = _problems(rows, case["expected"])
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        problems = [error]
    result_path.write_text(json.dumps({
        "case": case_id, "variant": variant, "repeat": repeat,
        "model": os.environ["LLM_MODEL"], "seconds": round(time.monotonic() - started, 3),
        "expected": case["expected"], "rows": rows, "problems": problems,
        "passed": not problems, "error": error, "provider_attempts": len(responses),
        "raw_responses": responses, "accepted_json": accepted_json,
        "evidence_provenance": case["provenance"],
    }, ensure_ascii=False, indent=2) + "\n")
    assert not problems, "; ".join(problems)


@pytest.mark.asyncio
async def test_frozen_baseline_retains_old_schema_with_single_list_consumer(mock_env, monkeypatch, tmp_path):
    from unittest.mock import AsyncMock
    from lib.infrastructure.ai_text_generation import generation

    baseline = json.loads((ROOT / "tests/fixtures/roster_prompt_evaluation.json").read_text())
    case = next(row for row in baseline["cases"] if row["id"] == "handles")
    expected = case["expected"]["people"]
    request = AsyncMock(return_value=json.dumps({"existing_persons": expected[:1], "additional_persons": expected[1:]}))
    monkeypatch.setattr(generation, "_request_text_waiting_out_rate_limits", request)
    monkeypatch.setenv("SICTIC_DISCOVERY_PROVIDER_EVALUATION", "1")
    monkeypatch.setenv("SICTIC_ROSTER_PROMPT_EVALUATION_OUTPUT", str(tmp_path / "evaluation"))
    await test_roster_prompt_against_frozen_evidence("handles", 1, "old", monkeypatch)
    result = json.loads((tmp_path / "evaluation/handles-old-1.json").read_text())
    assert result["passed"]
    assert len(result["rows"]) == len(expected)
    assert result["accepted_json"] == [{"existing_persons": expected[:1], "additional_persons": expected[1:]}]
    response_schema = request.await_args.kwargs["response_format"]["json_schema"]["schema"]
    assert set(response_schema["properties"]) == {"existing_persons", "additional_persons"}
