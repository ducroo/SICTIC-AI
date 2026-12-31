import asyncio
import json

import pytest
from pathlib import Path
from types import SimpleNamespace

from lib.batch_audit import batch_audit
from lib.batch_audit.checklist import parse_checklist
from lib.datasets.paths import dataset_location_for_domain
from lib.infrastructure.configuration import load_repository_config
from lib.storage import get_storage
from skills.dd_checks.dd_checks import (
    audit_instructions_with_context,
    chapter_by_chapter,
    find_industry_type,
    most_important_findings,
    parse_industry_type,
)

AUDIT_SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "config/dd_checks/audit_response_schema.json").read_text()
)


INDUSTRY_SCHEMA = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "config/dd_checks/industry_type_response_schema.json"
    ).read_text(encoding="utf-8")
)


@pytest.fixture
def pipeline_engine(monkeypatch):
    """Let dd_checks use the pipeline engine instead of the configured agent."""
    from copy import deepcopy
    from skills.dd_checks import dd_checks as module

    config = deepcopy(load_repository_config())
    config["dd_checks"]["settings"]["engine"] = "pipeline"
    monkeypatch.setattr(module, "load_repository_config", lambda: config)
    return config


def _audit_insight(checks: list[tuple[str, str, int]]) -> SimpleNamespace:
    """Build a fake DD chapter audit from (number, name, importance) checks."""
    audit = {
        "schema_version": 2,
        "skill": "dd_checks",
        "checklist_title": "Example chapter",
        "dataset": "example-startup",
        "model": "ollama/test_model:1b",
        "generated_at": "2026-09-25T00:00:00Z",
        "response_schema": AUDIT_SCHEMA,
        "chapters": [{
            "number": "1.1",
            "title": "Example chapter",
            "checks": [
                {
                    "number": number,
                    "check": name,
                    "result": {
                        "status": "Borderline",
                        "importance": importance,
                        "rationale": f"Rationale for {name}.",
                        "source_documents": [],
                        "proposed_next_steps_and_questions": [],
                    },
                    "error": None,
                }
                for number, name, importance in checks
            ],
        }],
    }
    return SimpleNamespace(content=lambda: json.dumps(audit))


@pytest.mark.asyncio
async def test_public_batch_audit_returns_json_insight(mock_env, monkeypatch):
    get_storage().mkdir(
        dataset_location_for_domain("example-startup", "startups").raw_rel
    )

    async def fake_dataset_chat(**_kwargs):
        return {
            "status": "Fine",
            "rationale": "Evidence found",
            "source_documents": ["Pitch Deck — page 1"],
            "proposed_next_steps_and_questions": [],
        }

    monkeypatch.setattr(
        "lib.batch_audit.engine.llm_model",
        lambda: "google/gemini-2.5-pro",
    )
    monkeypatch.setattr(
        "lib.batch_audit.engine.dataset_chat_json",
        fake_dataset_chat,
    )

    insight = await batch_audit(
        "example-startup",
        """# Commercial

## Traction

### Customer traction

Is there evidence of customer traction?

**Keywords:** customers, revenue
""",
        skill_name="dd_checks",
        llm_instructions="Return JSON.",
        response_schema=AUDIT_SCHEMA,
    )

    audit = json.loads(insight.content())
    assert insight.filename == "dd_checks-commercial-gemini-2-5-pro.json"
    assert insight.directory.endswith("/insights/batch_audit")
    assert audit["chapters"][0]["checks"][0]["result"]["status"] == "Fine"


def test_parse_industry_type_validates_structured_response():
    response = json.dumps(
        {
            "industry_type": "software",
            "confidence": 95,
            "evidence": ["The product is delivered as SaaS."],
        }
    )

    result = parse_industry_type(
        response,
        {"biology", "hardware", "software", "general"},
        INDUSTRY_SCHEMA,
    )

    assert result == "software"


def test_parse_industry_type_defaults_to_general_for_null_classification():
    result = parse_industry_type(
        json.dumps(
            {"industry_type": None, "confidence": 0, "evidence": []}
        ),
        {"biology", "hardware", "software", "general"},
        INDUSTRY_SCHEMA,
    )

    assert result == "general"


@pytest.mark.asyncio
async def test_find_industry_type_uses_default_retrieval_chunk_count(monkeypatch):
    calls = {}

    async def fake_dataset_chat(*args, **kwargs):
        calls["kwargs"] = kwargs
        return {
            "industry_type": "hardware",
            "confidence": 95,
            "evidence": ["The company manufactures a device."],
        }

    monkeypatch.setattr(
        "skills.dd_checks.dd_checks.dataset_chat_json",
        fake_dataset_chat,
    )

    result = await find_industry_type(
        "sample-technology",
        {
            "industry_type_query": "classify the startup",
            "industry_type_llm_instructions": "choose one industry type",
            "industry_type_response_schema": INDUSTRY_SCHEMA,
        },
        {"biology", "general", "hardware", "software"},
    )

    assert result == "hardware"
    assert "max_chunks" not in calls["kwargs"]
    schema = calls["kwargs"]["schema"]
    assert schema["properties"]["industry_type"]["enum"] == [
        "biology",
        "general",
        "hardware",
        "software",
        None,
    ]


@pytest.mark.asyncio
async def test_find_industry_type_supplies_business_reviewer(monkeypatch):
    reviews = []

    async def fake_dataset_chat(*_args, **kwargs):
        reviewer = kwargs["reviewer"]
        reviews.append(
            reviewer(
                {
                    "industry_type": "hardware",
                    "confidence": 50,
                    "evidence": [],
                }
            )
        )
        return {
            "industry_type": "software",
            "confidence": 95,
            "evidence": ["The product is delivered as SaaS."],
        }

    monkeypatch.setattr(
        "skills.dd_checks.dd_checks.dataset_chat_json",
        fake_dataset_chat,
    )

    result = await find_industry_type(
        "example-startup",
        {
            "industry_type_query": "classify the startup",
            "industry_type_llm_instructions": "choose one industry type",
            "industry_type_response_schema": INDUSTRY_SCHEMA,
        },
        {"general", "hardware", "software"},
    )

    assert result == "software"
    assert reviews[0].problems == (
        "Product-type classification requires evidence when a type is selected.",
    )


@pytest.mark.asyncio
async def test_dd_chapters_submit_audits_concurrently_in_output_order(
    monkeypatch,
):
    from skills.dd_checks import dd_checks as module

    started = []
    all_started = asyncio.Event()
    release = asyncio.Event()

    async def fake_batch_audit(**kwargs):
        checklist = kwargs["checklist_markdown"]
        started.append(checklist)
        if len(started) == 2:
            all_started.set()
        await release.wait()
        return type("Audit", (), {"content": lambda self: checklist})()

    monkeypatch.setattr(module, "batch_audit", fake_batch_audit)
    monkeypatch.setattr(module, "validate_audit_document", lambda _value, **_kwargs: {})
    monkeypatch.setattr(
        module,
        "json_to_markdown_table",
        lambda insight: insight.content(),
    )

    task = asyncio.create_task(
        chapter_by_chapter(
            "example-startup",
            ["commercial", "legal"],
            "software",
            {
                "audit_response_schema": AUDIT_SCHEMA,
                "checklists": {
                    "commercial_general": '"commercial checklist"',
                    "legal_software": '"legal checklist"',
                }
            },
            "Shared audit instructions",
        )
    )

    await asyncio.wait_for(all_started.wait(), timeout=1)
    assert started == ['"commercial checklist"', '"legal checklist"']
    release.set()

    chapters = await task
    assert [chapter.section for chapter in chapters] == [
        '## Chapter: commercial\n\n"commercial checklist"\n',
        '## Chapter: legal\n\n"legal checklist"\n',
    ]
    assert [chapter.audit.content() for chapter in chapters] == [
        '"commercial checklist"',
        '"legal checklist"',
    ]


@pytest.mark.asyncio
async def test_find_industry_type_preserves_missing_evidence_fallback(
    monkeypatch,
):
    calls = 0

    async def fake_dataset_chat(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        return None

    monkeypatch.setattr(
        "skills.dd_checks.dd_checks.dataset_chat_json",
        fake_dataset_chat,
    )

    result = await find_industry_type(
        "example-startup",
        {
            "industry_type_query": "classify the startup",
            "industry_type_llm_instructions": "choose one industry type",
            "industry_type_response_schema": INDUSTRY_SCHEMA,
        },
        {"general", "hardware", "software"},
    )

    assert result == "general"
    assert calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("industry", ["general", "biology", "hardware", "software"])
async def test_configured_dd_product_fallback_preserves_specialist_selection(
    mock_env, monkeypatch, industry,
):
    from skills.dd_checks import dd_checks as module

    config = load_repository_config("dd_checks")
    chapters = sorted({key.rsplit("_", 1)[0] for key in config["checklists"]})
    selected = []

    async def audit(**kwargs):
        selected.append(parse_checklist(kwargs["checklist_markdown"]))
        return SimpleNamespace(content=lambda: "{}")

    monkeypatch.setattr(module, "batch_audit", audit)
    monkeypatch.setattr(module, "validate_audit_document", lambda value, **_kwargs: value)
    monkeypatch.setattr(module, "json_to_markdown_table", lambda insight: "table")
    chapter_audits = await chapter_by_chapter(
        "example-startup", chapters, industry, config, "Audit instructions",
    )

    assert len(chapter_audits) == len(selected) == 7
    product = selected[-1]
    expected = parse_checklist(config["checklists"][f"7_product_{industry}"])
    assert product == expected
    assert all(check.number.startswith("7.") for chapter in product.chapters for check in chapter.checks)
    assert "## Chapter: 7_product" in chapter_audits[-1].section


@pytest.mark.asyncio
@pytest.mark.parametrize('change', [None, 'revision', 'config', 'manual'])
async def test_dd_final_report_reuse_precedes_classification(
    mock_env, monkeypatch, pipeline_engine, change,
):
    from copy import deepcopy
    from unittest.mock import AsyncMock
    from lib.datasets.manifest import IngestionManifest
    from lib.insights import InsightFile
    from skills.dd_checks import dd_checks as module

    storage = get_storage()
    location = dataset_location_for_domain('example-startup', 'startups')
    storage.mkdir(location.raw_rel)
    manifest = IngestionManifest(storage, location.parsed_rel)
    manifest.indexed_dataset_revision = 'revision-1'
    manifest.save()
    model = 'ollama/test_model:1b'
    monkeypatch.setenv('RANKED_LLMS', model)
    monkeypatch.setattr(module, 'llm_model', lambda: model)
    prepare = AsyncMock(return_value=SimpleNamespace(dataset_slug='example-startup'))
    monkeypatch.setattr('lib.startups.sources.ensure_startup_dataset', prepare)
    sync = AsyncMock()
    monkeypatch.setattr(module, 'sync_datasets', sync)
    classify = AsyncMock(return_value='general')
    chapters = AsyncMock(return_value=[module.ChapterAudit(
        section='## Chapter\nAccepted assessment.',
        audit=_audit_insight([('1.1.1', 'Accepted', 5)]),
    )])
    monkeypatch.setattr(module, 'find_industry_type', classify)
    monkeypatch.setattr(module, 'chapter_by_chapter', chapters)

    [first] = await module.dd_checks('example-startup')
    classify.reset_mock()
    chapters.reset_mock()
    if change == 'revision':
        async def update_revision(*args, **kwargs):
            manifest.indexed_dataset_revision = 'revision-2'
            manifest.save()
        sync.side_effect = update_revision
    elif change == 'config':
        config = deepcopy(pipeline_engine)
        config['dd_checks']['audit_instructions'] += '\nChanged assessment guidance.'
        monkeypatch.setattr(module, 'load_repository_config', lambda: config)
    elif change == 'manual':
        manual = InsightFile('example-startup', 'dd_checks', 'manual')
        manual.save('# Reviewed DD report')

    [second] = await module.dd_checks('example-startup')
    assert sync.await_count == 2
    if change in {'revision', 'config'}:
        classify.assert_awaited_once()
        chapters.assert_awaited_once()
    else:
        classify.assert_not_awaited()
        chapters.assert_not_awaited()
        assert second.path == (manual.path if change == 'manual' else first.path)
        assert second.content() == ('# Reviewed DD report' if change == 'manual' else first.content())


def test_every_dd_industry_type_has_a_configured_focus(mock_env):
    config = load_repository_config("dd_checks")
    industry_types = {key.rsplit("_", 1)[1] for key in config["checklists"]}

    assert industry_types == set(config["industry_focus"])
    for industry_type in industry_types:
        instructions = audit_instructions_with_context(config, industry_type)
        assert instructions.startswith(config["audit_instructions"])
        assert f"Product type: {industry_type}" in instructions
        assert instructions.endswith(config["industry_focus"][industry_type])


def test_dd_audit_context_requires_configured_industry_focus():
    with pytest.raises(
        ValueError,
        match="industry_focus requires an entry for industry type 'biology'",
    ):
        audit_instructions_with_context(
            {"audit_instructions": "Assess.", "industry_focus": {"general": "Focus."}},
            "biology",
        )


@pytest.mark.asyncio
async def test_dd_report_lists_most_important_findings_before_chapters(
    mock_env, monkeypatch, pipeline_engine,
):
    from unittest.mock import AsyncMock
    from skills.dd_checks import dd_checks as module

    get_storage().mkdir(
        dataset_location_for_domain("example-startup", "startups").raw_rel
    )
    model = "ollama/test_model:1b"
    monkeypatch.setenv("RANKED_LLMS", model)
    monkeypatch.setattr(module, "llm_model", lambda: model)
    monkeypatch.setattr(
        "lib.startups.sources.ensure_startup_dataset",
        AsyncMock(return_value=SimpleNamespace(dataset_slug="example-startup")),
    )
    monkeypatch.setattr(module, "sync_datasets", AsyncMock())
    monkeypatch.setattr(module, "find_industry_type", AsyncMock(return_value="biology"))
    chapters = AsyncMock(return_value=[
        module.ChapterAudit(
            section="## Chapter: 3_team\n\nTeam table\n",
            audit=_audit_insight([("3.1.1", "Org chart", 3), ("3.1.2", "Founder IP", 7)]),
        ),
        module.ChapterAudit(
            section="## Chapter: 7_product\n\nProduct table\n",
            audit=_audit_insight([("7.1.1", "Clinical data", 9)]),
        ),
    ])
    monkeypatch.setattr(module, "chapter_by_chapter", chapters)

    [insight] = await module.dd_checks("example-startup")
    report = insight.content()

    config = load_repository_config("dd_checks")
    assert chapters.await_args.args[4] == audit_instructions_with_context(config, "biology")
    assert "**Product type:** biology" in report
    top_findings = most_important_findings(report)
    assert top_findings is not None
    assert (
        report.index(top_findings)
        < report.index("## Chapter: 3_team")
        < report.index("## Chapter: 7_product")
    )
    assert top_findings.index("| 9 | 7.1.1 |") < top_findings.index("| 7 | 3.1.2 |")
    # The configured minimum importance is 6.
    assert "3.1.1" not in top_findings


@pytest.mark.asyncio
async def test_assess_dd_dataset_uses_the_pipeline_with_the_agent_engine(
    mock_env, monkeypatch,
):
    """dataroom_review calls assess_dd_dataset; it stays on the pipeline."""
    from unittest.mock import AsyncMock
    from skills.dd_checks import agent
    from skills.dd_checks import dd_checks as module

    assert load_repository_config("dd_checks")["settings"]["engine"] == "agent"
    get_storage().mkdir(
        dataset_location_for_domain("uploaded-room", "generated").raw_rel
    )
    model = "ollama/test_model:1b"
    monkeypatch.setenv("RANKED_LLMS", model)
    monkeypatch.setattr(module, "llm_model", lambda: model)
    monkeypatch.setattr(module, "sync_datasets", AsyncMock())
    monkeypatch.setattr(module, "find_industry_type", AsyncMock(return_value="software"))
    chapters = AsyncMock(return_value=[
        module.ChapterAudit(
            section="## Chapter: 3_team\n\nTeam table\n",
            audit=_audit_insight([("3.1.1", "Org chart", 7)]),
        ),
    ])
    monkeypatch.setattr(module, "chapter_by_chapter", chapters)
    agent_run = AsyncMock()
    monkeypatch.setattr(agent, "agent_dd_checks", agent_run)

    [insight] = await module.assess_dd_dataset(
        "uploaded-room", skill_name="dataroom_review", report_title="Data-room review",
    )

    chapters.assert_awaited_once()
    agent_run.assert_not_awaited()
    assert insight.content().startswith("# Data-room review\n\n**Product type:** software")


def test_most_important_findings_returns_only_that_section():
    report = (
        "# DD\n\n**Industry type:** software\n\n"
        "## Most important findings\n\nIntroduction.\n\n| 9 | 1.1.1 |\n\n"
        "## Chapter: 1_elevator\n\nAll checks.\n"
    )

    assert most_important_findings(report) == (
        "## Most important findings\n\nIntroduction.\n\n| 9 | 1.1.1 |"
    )
    assert most_important_findings("# Reviewed DD report\n\n## Chapter: 1\n") is None
