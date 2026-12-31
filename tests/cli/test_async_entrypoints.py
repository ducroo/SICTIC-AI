from typer.testing import CliRunner


class FakeInsight:
    def __init__(self, path: str, content: str):
        self.path = path
        self._content = content

    def content(self):
        return self._content


def test_llm_chat_cli_awaits_async_function(mocker):
    from skills.llm_chat.__main__ import app

    async def fake_llm_chat(prompt):
        return "mocked response"

    mocker.patch(
        "skills.llm_chat.__main__.generate_markdown",
        side_effect=fake_llm_chat,
    )
    result = CliRunner().invoke(app, ["hello"])

    assert result.exit_code == 0
    assert "mocked response" in result.output
    assert "coroutine object" not in result.output


def test_startup_traction_cli_awaits_async_function(mocker):
    from skills.startup_traction.__main__ import app

    async def fake_startup_traction(startup, *, force_refresh):
        return [FakeInsight(f"insights/{startup}/traction.md", f"traction for {startup}")]

    mocker.patch("skills.startup_traction.startup_traction.startup_traction", side_effect=fake_startup_traction)
    result = CliRunner().invoke(app, ["--startup", "avientus"])

    assert result.exit_code == 0
    assert "traction for avientus" in result.output
    assert "coroutine object" not in result.output


def test_dd_checks_cli_awaits_async_function(mocker):
    from skills.dd_checks.__main__ import app

    async def fake_dd_checks(startup, *, force_refresh):
        return [FakeInsight(f"insights/{startup}/dd.md", "DD checks complete")]

    mocker.patch("skills.dd_checks.dd_checks.dd_checks", side_effect=fake_dd_checks)
    result = CliRunner().invoke(app, ["--startup", "avientus"])

    assert result.exit_code == 0
    assert "DD checks complete" in result.output
    assert "insights/avientus/dd.md" in result.output
    assert "coroutine object" not in result.output


def test_dd_priorities_cli_awaits_async_function(mocker):
    from skills.dd_priorities.__main__ import app

    async def fake_dd_priorities(startup, *, force_refresh):
        return [
            FakeInsight(
                f"insights/{startup}/dd_priorities.md",
                "DD priorities complete",
            )
        ]

    mocker.patch(
        "skills.dd_priorities.dd_priorities.dd_priorities",
        side_effect=fake_dd_priorities,
    )
    result = CliRunner().invoke(app, ["--startup", "avientus"])

    assert result.exit_code == 0
    assert "DD priorities complete" in result.output
    assert "insights/avientus/dd_priorities.md" in result.output
    assert "coroutine object" not in result.output


def test_submission_ready_cli_awaits_async_function(mocker):
    from skills.submission_ready.__main__ import app

    async def fake_submission_ready(startups, *, force_refresh):
        return [
            FakeInsight(
                f"insights/{startups[0]}/submission_ready.md",
                "Submission ready",
            )
        ]

    mocker.patch(
        "skills.submission_ready.submission_ready.submission_ready",
        side_effect=fake_submission_ready,
    )
    result = CliRunner().invoke(app, ["--startup", "avientus"])

    assert result.exit_code == 0
    assert "insights/avientus/submission_ready.md" in result.output
    assert "coroutine object" not in result.output
