import time

from lib.datasets.state import (
    MARKER_TEXT,
    activate_dataset,
    archive_dataset,
    dataset_archived_marker_path,
    is_active_dataset,
)
from lib.storage import get_storage
from lib.datasets.paths import (
    dataset_active_marker_path,
    dataset_location_for_domain,
)


def _create_startup_dataset():
    get_storage().mkdir(
        dataset_location_for_domain("SampleCo", "startups").raw_rel
    )


def test_activate_dataset_writes_current_active_marker(mock_env):
    _create_startup_dataset()
    storage = get_storage()
    # Take the start time from a file: file times can lag slightly behind time.time().
    raw_folder = dataset_location_for_domain("SampleCo", "startups").raw_rel
    earlier_file = f"{raw_folder}/earlier.md"
    storage.write_text(earlier_file, "earlier")
    started_at = storage.mtime(earlier_file)
    activate_dataset("SampleCo")

    active_marker = dataset_active_marker_path("SampleCo")
    archived_marker = dataset_archived_marker_path("SampleCo")

    assert storage.exists(active_marker)
    assert not storage.exists(archived_marker)
    assert storage.read_text(active_marker) == MARKER_TEXT
    assert storage.mtime(active_marker) >= started_at
    assert is_active_dataset("SampleCo")


def test_archive_dataset_replaces_active_marker_with_archived_marker(mock_env):
    _create_startup_dataset()
    activate_dataset("SampleCo")
    archive_dataset("SampleCo")

    storage = get_storage()
    active_marker = dataset_active_marker_path("SampleCo")
    archived_marker = dataset_archived_marker_path("SampleCo")

    assert not storage.exists(active_marker)
    assert storage.exists(archived_marker)
    assert storage.read_text(archived_marker) == MARKER_TEXT
    assert not is_active_dataset("SampleCo")


def test_activate_dataset_replaces_archived_marker_with_active_marker(mock_env):
    _create_startup_dataset()
    archive_dataset("SampleCo")
    activate_dataset("SampleCo")

    storage = get_storage()
    active_marker = dataset_active_marker_path("SampleCo")
    archived_marker = dataset_archived_marker_path("SampleCo")

    assert storage.exists(active_marker)
    assert not storage.exists(archived_marker)
    assert storage.read_text(active_marker) == MARKER_TEXT


def test_archive_dataset_by_age_writes_archived_marker(mock_env):
    _create_startup_dataset()
    activate_dataset("SampleCo")
    storage = get_storage()
    active_marker = dataset_active_marker_path("SampleCo")
    old_mtime = time.time() - (2 * 86400)
    storage.set_mtime(active_marker, old_mtime)

    archive_dataset(age_days=1)

    assert not storage.exists(active_marker)
    assert storage.exists(dataset_archived_marker_path("SampleCo"))


def test_activate_dataset_does_not_touch_existing_marker(mock_env):
    _create_startup_dataset()
    activate_dataset("SampleCo")
    storage = get_storage()
    marker = dataset_active_marker_path("SampleCo")
    original_mtime = 1_700_000_000.0
    storage.set_mtime(marker, original_mtime)

    activate_dataset("SampleCo")

    assert storage.mtime(marker) == original_mtime
