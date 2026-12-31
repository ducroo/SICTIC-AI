from types import SimpleNamespace

from typer.testing import CliRunner
from lib.startups.dealum import DealumApplicationNotFoundError


def _result(name: str, *, found: bool = True):
    slug = name.lower().replace(" ", "-")
    return SimpleNamespace(
        application_found=found,
        dataset_slug=slug,
        changed=True,
        downloaded_files=2,
        applications_imported=2,
        skipped_files=0,
        step="Jury",
        dealum_url=f"https://app.dealum.com/#/dealroom/19180?application={slug}",
        application_path=f"storage/startups/{slug}/datasets/dealum/2026-05-01/application.md.txt",
        manifest_path=f"storage/startups/{slug}/datasets/dealum/2026-05-01/manifest.json",
    )


def test_dealum_import_cli_imports_comma_separated_startups(mocker):
    from skills.dealum_import.__main__ import app

    imported = []

    async def fake_dealum_import(name):
        imported.append(name)
        return _result(name)

    mocker.patch(
        "skills.dealum_import.__main__.dealum_import",
        side_effect=fake_dealum_import,
    )

    result = CliRunner().invoke(app, ["SampleCo, testco, sample medicine"])

    assert result.exit_code == 0
    assert imported == ["SampleCo", "testco", "sample medicine"]
    assert "Imported sampleco" in result.output
    assert "Imported testco" in result.output
    assert "Imported sample-medicine" in result.output
    assert "applications=2" in result.output
    assert "DEALUM_URL: https://app.dealum.com/#/dealroom/19180?application=sampleco" in result.output


def test_dealum_import_cli_continues_after_missing_application(mocker):
    from skills.dealum_import.__main__ import app

    imported = []

    async def fake_dealum_import(name):
        imported.append(name)
        return _result(name, found=name != "missing")

    mocker.patch(
        "skills.dealum_import.__main__.dealum_import",
        side_effect=fake_dealum_import,
    )

    result = CliRunner().invoke(app, ["SampleCo, missing, testco"])

    assert result.exit_code == 1
    assert imported == ["SampleCo", "missing", "testco"]
    assert "No Dealum application found for missing." in result.output
    assert "Imported testco" in result.output


def test_dealum_import_cli_reports_reconciliation_failure_and_continues(mocker):
    from skills.dealum_import.__main__ import app

    imported = []

    async def fake_dealum_import(name):
        imported.append(name)
        if name == "unknownco":
            raise DealumApplicationNotFoundError(
                "No exact Dealum application match for 'unknownco'."
            )
        return _result(name)

    mocker.patch(
        "skills.dealum_import.__main__.dealum_import",
        side_effect=fake_dealum_import,
    )

    result = CliRunner().invoke(app, ["SampleCo, unknownco, testco"])

    assert result.exit_code == 1
    assert imported == ["SampleCo", "unknownco", "testco"]
    assert "Could not reconcile unknownco" in result.output
    assert "Imported testco" in result.output
