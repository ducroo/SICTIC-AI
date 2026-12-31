import pytest
from aiohttp.test_utils import TestClient, TestServer

from spike.web import create_app


@pytest.mark.asyncio
async def test_skill_endpoint_reports_a_failed_skill_as_an_error(monkeypatch):
    from skills.harness import harness

    async def handler(args):
        raise RuntimeError("Model is unavailable")

    monkeypatch.setenv("SPIKE_REQUIRE_APP_CHECK", "0")
    monkeypatch.setenv("SPIKE_REQUIRE_AUTH", "0")
    monkeypatch.setattr(harness, "build_registry", lambda: {
        "/fail": harness.HarnessCommand("/fail", "/fail", "Fail.", handler),
    })

    async with TestClient(TestServer(create_app())) as client:
        response = await client.post("/api/skill", json={"skill": "fail", "args": ""})
        body = await response.json()

    assert response.status == 500
    assert body == {"error": "Error: Model is unavailable"}


@pytest.mark.asyncio
@pytest.mark.parametrize(("skill", "args", "message"), [
    ("sync", "", "Invalid arguments for /sync"),
    ("sync", '"unclosed', "Parse error"),
    ("dataset_chat", "example", "Missing question"),
])
async def test_skill_endpoint_reports_invalid_arguments_as_a_bad_request(monkeypatch, skill, args, message):
    monkeypatch.setenv("SPIKE_REQUIRE_APP_CHECK", "0")
    monkeypatch.setenv("SPIKE_REQUIRE_AUTH", "0")

    async with TestClient(TestServer(create_app())) as client:
        response = await client.post("/api/skill", json={"skill": skill, "args": args})
        body = await response.json()

    assert response.status == 400
    assert message in body["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("args,message", [
    ('--criteria text --criteria-file "{job}"', "Use either --criteria or --criteria-file"),
    ("--criteria-file /missing/job.md", "is not a file"),
])
async def test_skill_endpoint_reports_invalid_recruiting_input_as_a_bad_request(monkeypatch, tmp_path, args, message):
    monkeypatch.setenv("SPIKE_REQUIRE_APP_CHECK", "0")
    monkeypatch.setenv("SPIKE_REQUIRE_AUTH", "0")
    job = tmp_path / "job.md"
    job.write_text("Job advert")

    async with TestClient(TestServer(create_app())) as client:
        response = await client.post("/api/skill", json={
            "skill": "recruiting", "args": f"example {args.format(job=job)}",
        })
        body = await response.json()

    assert response.status == 400
    assert message in body["error"]
