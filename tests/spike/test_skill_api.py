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
