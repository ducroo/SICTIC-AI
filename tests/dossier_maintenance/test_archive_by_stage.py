import json

import pytest
from typer.testing import CliRunner

from lib.datasets.paths import dataset_location_for_domain
from lib.datasets.state import activate_dataset, archive_dataset, is_active_dataset, is_archived_dataset
from lib.startups.dealum.manifest import dealum_manifest_path
from lib.storage import get_storage
from skills.dossier_maintenance.__main__ import app
from skills.dossier_maintenance.maintenance import archive_by_stage


@pytest.fixture
def applications(mock_env, mocker):
    mocker.patch("lib.infrastructure.dealum.DealumAdapter.is_configured", return_value=True)
    return mocker.patch("lib.infrastructure.dealum.DealumAdapter.list_applications")


def dossier(name, domain="startups", active=True):
    raw = dataset_location_for_domain(name, domain).raw_rel
    get_storage().mkdir(raw)
    get_storage().write_text(f"{raw}/source.md", "Keep this")
    if active:
        activate_dataset(name)
    return raw


def test_preview_apply_and_repeat(applications):
    source = dossier("missing")
    dossier("reserve")
    dossier("jury-reject")
    dossier("other-reject", active=False)
    dossier("old")
    archive_dataset("old")
    activate_dataset("sictic-members")
    dossier("report", domain="generated", active=False)
    applications.return_value = [
        {"name": "Reserve", "step": "Not selected to pitch"},
        {"name": "Jury Reject", "step": "Rejected by Jury"},
        {"name": "Other Reject", "step": "Rejected for other reason"},
    ]
    runner = CliRunner()
    preview = runner.invoke(app, ["archive-by-stage"])
    assert preview.exit_code == 0, preview.output
    assert "Would archive 4" in preview.output
    assert "Absent from Dealum (1)\n  missing" in preview.output
    assert "Not selected to pitch (1)\n  reserve" in preview.output
    assert "Rejected by Jury (1)\n  jury-reject" in preview.output
    assert "Rejected for other reason (1)\n  other-reject" in preview.output
    applications.assert_called_once()
    assert is_active_dataset("missing")
    assert not is_archived_dataset("other-reject")

    result = runner.invoke(app, ["archive-by-stage", "--apply"])
    assert result.exit_code == 0, result.output
    assert "Archived 4." in result.output
    for name in ("missing", "reserve", "jury-reject", "other-reject", "old"):
        assert is_archived_dataset(name)
        assert not is_active_dataset(name)
    assert is_active_dataset("sictic-members")
    assert not is_archived_dataset("report")
    assert get_storage().read_text(f"{source}/source.md") == "Keep this"
    assert archive_by_stage(apply=True).already_archived == 5


def test_latest_stage_alias_and_possible_rename(applications):
    for name in ("legalform", "renamed", "pitched", "app", "selected"):
        dossier(name)
    get_storage().write_text(dealum_manifest_path("renamed"), json.dumps({"dealum_id": 42}))
    applications.return_value = [
        {"name": "LegalForm AG", "step": "Rejected by Jury", "createDate": "2025-01-01"},
        {"name": "LegalForm AG", "step": "Jury", "createDate": "2026-01-01"},
        {"name": "New name", "step": "Under Review", "id": "42"},
        {"name": "Pitched", "step": "Pitched @ SICTIC"},
        {"name": "App", "step": "Application"},
        {"name": "Selected", "step": "Selected (for Pitching)"},
    ]
    result = archive_by_stage(apply=True)
    assert not any(result.by_reason.values())
    assert result.possible_renames == ["renamed"]
    assert result.checked == 5


@pytest.mark.parametrize("rows", [
    [],
    [{"name": "second", "step": "Unknown"}],
    [{"name": "second", "step": "Jury"}, {"name": "second", "step": "Rejected by Jury"}],
    [{"step": "Under Review"}],
])
def test_invalid_snapshot_cannot_partially_archive(applications, rows):
    dossier("first")
    dossier("second")
    applications.return_value = rows
    with pytest.raises(ValueError):
        archive_by_stage(apply=True)
    assert is_active_dataset("first")
    assert is_active_dataset("second")


def test_dealum_failure_is_not_absence(applications):
    dossier("startup")
    applications.side_effect = RuntimeError("Dealum unavailable")
    result = CliRunner().invoke(app, ["archive-by-stage", "--apply"])
    assert result.exit_code != 0
    assert "Dealum unavailable" in result.output
    assert is_active_dataset("startup")
