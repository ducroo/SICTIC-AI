import pytest

from lib.datasets.data_room import DataRoom, split_into_parts
from lib.datasets.manifest import IngestionManifest
from lib.datasets.paths import dataset_location_for_domain
from lib.datasets.source import parsed_filepath
from lib.storage import get_storage

SETTINGS = {
    "max_read_characters": 60000,
    "max_search_results": 25,
    "search_excerpt_characters": 60,
    "document_preview_characters": 30,
}
DECK = (
    "<!-- sictic-page:1 -->\nAlpha Bio develops a diagnostic test.\n"
    "<!-- sictic-page:2 -->\nThe cap table lists two founders.\n"
    "<!-- sictic-page:3 -->\nRevenue in 2026 was CHF 120k.\n"
)


def make_startup(slug, documents):
    """Create a startup dossier with source files and their parsed Markdown."""
    storage = get_storage()
    location = dataset_location_for_domain(slug, "startups")
    storage.mkdir(location.raw_rel)
    for filename, parsed in documents.items():
        storage.write_text(f"{location.raw_rel}/{filename}", "source")
        storage.write_text(parsed_filepath(location.parsed_rel, filename), parsed)
    manifest = IngestionManifest(storage, location.parsed_rel)
    manifest.indexed_dataset_revision = "revision-1"
    manifest.save()
    return location


@pytest.fixture
def data_room(mock_env):
    make_startup("alpha-bio", {"data-room/deck.pdf": DECK, "data-room/notes.md": "No page markers here."})
    make_startup("beta-labs", {"data-room/secret.pdf": "<!-- sictic-page:1 -->\nBeta secret.\n"})
    return DataRoom.for_startup("alpha-bio", SETTINGS)


def test_documents_are_the_startups_current_sources_with_pages(data_room):
    listing = data_room.list_documents()

    assert "- data-room/deck.pdf (pages 1-3," in listing
    assert "- data-room/notes.md (no page numbers," in listing
    assert "secret" not in listing


def test_documents_are_listed_with_their_first_words_without_markup(mock_env):
    make_startup("gamma-ag", {
        "data-room/contrat.pdf": (
            "<!-- sictic-page:1 -->\n<!-- image -->\n## Contrat de services\n\n"
            "| Parties | Rôle |\n| --- | --- |\n| Gamma SA | Client |\n"
        ),
        "data-room/empty.pdf": "<!-- sictic-page:1 -->\n<!-- image -->\n",
    })
    data_room = DataRoom.for_startup("gamma-ag", SETTINGS)

    listing = data_room.list_documents()

    contract, empty = listing.splitlines()
    # The first 30 characters, without the image comment, heading and table markup.
    assert contract.startswith("- data-room/contrat.pdf (pages 1-1, ")
    assert contract.endswith(" characters): Contrat de services Parties Rô…")
    # A document without text shows no first words.
    assert empty.startswith("- data-room/empty.pdf (pages 1-1, ")
    assert empty.endswith(" characters)")


def test_read_document_returns_the_requested_pages(data_room):
    text = data_room.read_document("data-room/deck.pdf", 2, 3)

    assert "## data-room/deck.pdf, page 2\n\nThe cap table lists two founders." in text
    assert "page 3" in text
    assert "diagnostic test" not in text
    assert data_room.documents_read == {"data-room/deck.pdf"}


@pytest.mark.parametrize("document", [
    "data-room/secret.pdf",
    "../beta-labs/datasets/data-room/secret.pdf",
    "storage/startups/beta-labs/datasets/data-room/secret.pdf",
    "data-room/deck.pdf.md",
])
def test_read_document_rejects_anything_outside_the_startups_sources(data_room, document):
    assert data_room.read_document(document, None, None).startswith("Unknown document")
    assert data_room.documents_read == set()


def test_read_document_stops_at_the_reading_limit(data_room):
    data_room.max_read_characters = 80

    text = data_room.read_document("data-room/deck.pdf", None, None)

    assert "page 1" in text
    assert "Call read_document with first_page=2 to continue." in text


@pytest.mark.parametrize(("text", "parts"), [
    ("short", ["short"]),
    # At line breaks where possible, else at spaces.
    ("aaaa bbbb\ncccc dddd", ["aaaa", "bbbb", "cccc", "dddd"]),
    # A line without spaces is cut at the limit.
    ("abcdefghij", ["abcdefgh", "ij"]),
])
def test_long_text_is_split_into_parts_within_the_limit(text, parts):
    assert split_into_parts(text, 8) == parts


# Twelve table rows of 16 characters each: four fit into 80 characters.
ROWS = [f"| Row {number:02} | {number * 10:03} |" for number in range(1, 13)]


def test_a_long_document_without_page_numbers_is_read_in_parts(mock_env):
    make_startup("gamma-ag", {"data-room/plan.xlsx": "\n".join(ROWS)})
    data_room = DataRoom.for_startup("gamma-ag", {**SETTINGS, "max_read_characters": 80})

    reads = [data_room.read_document("data-room/plan.xlsx", None, None, part) for part in (None, 2, 3)]

    assert reads[0].startswith("## data-room/plan.xlsx, page n/a, part 1 of 3\n\n| Row 01 | 010 |")
    assert reads[0].endswith(
        "[Stopped before page n/a, part 2 of 3 to stay within the reading limit. "
        "Call read_document with part=2 to continue.]"
    )
    assert "Call read_document with part=3 to continue." in reads[1]
    assert "Stopped" not in reads[2]
    # Every row is read once and whole.
    assert [line for text in reads for line in text.splitlines() if line.startswith("| Row")] == ROWS


def test_a_long_page_is_read_in_parts_and_keeps_its_page_number(mock_env):
    make_startup("gamma-ag", {"data-room/report.pdf": (
        "<!-- sictic-page:1 -->\nSummary.\n<!-- sictic-page:2 -->\n"
        + "\n".join(ROWS) + "\n<!-- sictic-page:3 -->\nEnd.\n"
    )})
    data_room = DataRoom.for_startup("gamma-ag", {**SETTINGS, "max_read_characters": 80})

    first = data_room.read_document("data-room/report.pdf", 2, None, None)
    last = data_room.read_document("data-room/report.pdf", 2, None, 3)

    assert first.startswith("## data-room/report.pdf, page 2, part 1 of 3\n\n| Row 01 |")
    assert "Call read_document with first_page=2 and part=2 to continue." in first
    assert last.startswith("## data-room/report.pdf, page 2, part 3 of 3\n\n| Row 09 |")
    assert "Call read_document with first_page=3 to continue." in last
    assert data_room.read_document("data-room/report.pdf", 2, None, 4) == (
        "data-room/report.pdf, page 2 has 3 parts, so there is no part 4."
    )
    assert data_room.read_document("data-room/report.pdf", 1, None, 2) == (
        "data-room/report.pdf, page 1 has 1 part, so there is no part 2."
    )


def test_search_text_names_the_part_of_a_long_page(mock_env):
    make_startup("gamma-ag", {"data-room/plan.xlsx": "\n".join(ROWS)})
    data_room = DataRoom.for_startup("gamma-ag", {**SETTINGS, "max_read_characters": 80})

    assert data_room.search_text("Row 11").startswith("- data-room/plan.xlsx, page n/a, part 3 of 3: …")


def test_search_text_returns_document_page_and_excerpt(data_room):
    assert "- data-room/deck.pdf, page 2: …The cap table lists two founders.…" in (
        data_room.search_text("cap table")
    )
    # An invalid regular expression is searched as plain text.
    assert data_room.search_text("CHF 120k (").startswith("No matches")
    assert "page 3" in data_room.search_text("CHF 120k")
    data_room.max_search_results = 1
    assert "More matches exist" in data_room.search_text("a")


def test_a_folder_limits_the_documents_to_that_folder(mock_env):
    make_startup("delta-ag", {
        "dealum/2026-10-29/application.md.txt": "The founders are based in Zurich.",
        "dealum/2026-10-29/documents/deck.pdf": "<!-- sictic-page:1 -->\nDelta builds sensors.\n",
        "dealum/2025-03-01/application.md.txt": "An earlier application.",
        "data-room/plan.xlsx": "Plan",
    })

    data_room = DataRoom.for_startup("delta-ag", SETTINGS, folder="dealum/2026-10-29/")

    assert list(data_room.parsed_paths) == [
        "dealum/2026-10-29/application.md.txt",
        "dealum/2026-10-29/documents/deck.pdf",
    ]
    assert data_room.read_document("dealum/2025-03-01/application.md.txt", None, None).startswith(
        "Unknown document"
    )
    assert data_room.search_text("earlier").startswith("No matches")
    assert list(DataRoom.for_startup("delta-ag", SETTINGS, folder="dealum/2026-10-29").parsed_paths) == (
        list(data_room.parsed_paths)
    )
