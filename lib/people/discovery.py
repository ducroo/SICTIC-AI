"""Read and render the authoritative editable person roster. No discovery."""

from collections.abc import Callable
from typing import List

from lib.infrastructure.logging import get_logger
from lib.insights import InsightFile
from lib.markdown_tables import CELL_SPLIT_RE, is_separator_row, split_cells
from lib.people.linkedin import extract_linkedin_id
from lib.people.model import Person, normalize_email_addresses
from lib.slugify import slugify
from lib.storage import get_storage

logger = get_logger(__name__)



def _manual_header_key(value: str) -> str:
    normalized = value.strip().lower().replace("_", "-")
    if normalized in {"fullname", "full-name"}:
        return "full-name"
    if normalized in {"linkedinid", "linkedin-id"}:
        return "linkedin-id"
    if normalized in {"emailaddresses", "email-addresses"}:
        return "email-addresses"
    return normalized

def _markdown_cell_text(cell: str) -> str:
    return cell.strip().replace("\\_", "_").replace("\\-", "-").replace("\\=", "=")


def _markdown_table_cell(value: str) -> str:
    return value.replace("|", "\\|").strip()


def rewrite_roster_linkedin_cells(
    content: str, replacement: Callable[[str, int], str | None],
) -> str:
    """Rewrite populated LinkedIn ID cells while preserving the Markdown around them."""
    lines = content.splitlines(keepends=True)
    column = None
    for index, line in enumerate(lines):
        if not line.strip().startswith("|") or not line.strip().endswith("|"):
            column = None
            continue
        cells = split_cells(line)
        headers = [_manual_header_key(_markdown_cell_text(cell)) for cell in cells]
        if "full-name" in headers and "linkedin-id" in headers:
            column = headers.index("linkedin-id")
            continue
        if column is None or is_separator_row(line):
            continue
        if column >= len(cells):
            raise ValueError(f"Roster row {index + 1} has no LinkedIn-ID cell")
        raw = _markdown_cell_text(cells[column])
        if not raw:
            continue
        value = replacement(raw, index + 1)
        if value is None or value == raw:
            continue
        parts = CELL_SPLIT_RE.split(line)
        cell = parts[column + 1]
        leading = cell[:len(cell) - len(cell.lstrip())]
        trailing = cell[len(cell.rstrip()):]
        parts[column + 1] = leading + value + trailing
        lines[index] = "|".join(parts)
    return "".join(lines)


def _parse_manual_persons_table(content: str) -> List[Person] | None:
    persons: List[Person] = []
    seen = set()
    header = None

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        if stripped.lower().startswith(("http://", "https://")) and "linkedin.com/" in stripped.lower():
            linkedin_slug = extract_linkedin_id(stripped)
            key = linkedin_slug.lower()
            if key not in seen:
                seen.add(key)
                persons.append(
                    Person(
                        linkedin_id=linkedin_slug,
                    )
                )
            continue

        if not stripped.startswith("|") or not stripped.endswith("|"):
            continue

        cells = [_markdown_cell_text(cell) for cell in stripped.strip("|").split("|")]
        normalized = [_manual_header_key(cell) for cell in cells]
        if header is None:
            if "full-name" not in normalized or "linkedin-id" not in normalized:
                continue
            header = normalized
            continue

        if all(set(cell) <= {"-", ":"} for cell in cells):
            continue

        values = dict(zip(header, cells))
        full_name = values.get("full-name", "").strip()
        linkedin_id = values.get("linkedin-id", "").strip()
        email_addresses = normalize_email_addresses(values.get("email-addresses", ""))
        linkedin_id = extract_linkedin_id(linkedin_id)

        if not full_name and not linkedin_id and not email_addresses:
            continue

        key = linkedin_id.lower() if linkedin_id else ",".join(email_addresses) or f"name:{slugify(full_name)}"
        if key in seen:
            continue
        seen.add(key)
        persons.append(
            Person(
                full_name=full_name,
                linkedin_id=linkedin_id,
                email_addresses=email_addresses,
            )
        )

    return persons if header is not None or persons else None


def _render_manual_persons_table(dataset_name: str, persons: List[Person], *, generated: InsightFile | None = None) -> str:
    reminder = "Deal leads, feel free to add or remove employees - SICTIC-AI will remember the edits; this file will never be overwritten."
    if generated is not None:
        manual = InsightFile(dataset=generated.dataset, skill="persons_in_dataset", model="manual")
        reminder = (
            f"Deal lead: if you edit this roster, rename `{generated.filename}` to "
            f"`{manual.filename}`. Model-generated files may be regenerated; the manual "
            "file takes precedence and will never be overwritten by automated discovery."
        )
    lines = [
        f"# Persons in {dataset_name}",
        "",
        reminder,
        "",
        "| full-name | linkedin-id | email-addresses |",
        "|---|---|---|",
    ]
    for person in persons:
        lines.append(
            f"| {_markdown_table_cell(person.full_name)} | "
            f"{_markdown_table_cell(extract_linkedin_id(person.linkedin_id))} | "
            f"{_markdown_table_cell(', '.join(person.email_addresses))} |"
        )
    return "\n".join(lines) + "\n"


def manual_persons_in_dataset(dataset_name: str) -> List[Person] | None:
    """Read the authoritative editable roster without discovery or enrichment."""
    insight = InsightFile(
        dataset=slugify(dataset_name), skill="persons_in_dataset", model="manual"
    )
    storage = get_storage()
    if not storage.exists(insight.path):
        return None
    persons = _parse_manual_persons_table(storage.read_text(insight.path))
    if persons is None:
        raise ValueError(f"Unsupported manual persons roster: {insight.path}")
    logger.info("[%s] Loaded %d persons from manual roster %s", dataset_name, len(persons), insight.path)
    return persons


def persons_in_dataset(dataset_name: str) -> List[Person]:
    """Read the roster for synchronous consumers; discovery belongs to the skill."""
    persons = manual_persons_in_dataset(dataset_name)
    if persons is None and slugify(dataset_name) != "sictic-members":
        insight = InsightFile(slugify(dataset_name), "persons_in_dataset", "manual").find(selection="any")
        if insight is not None:
            persons = read_persons_roster(insight)
    if persons is None:
        raise FileNotFoundError(
            f"No persons roster for {dataset_name}; run the persons_in_dataset skill first."
        )
    return persons


def read_persons_roster(insight: InsightFile) -> List[Person]:
    """Parse the exact selected roster, without selecting a different model."""
    persons = _parse_manual_persons_table(insight.content())
    if persons is None:
        raise ValueError(f"Unsupported persons roster: {insight.path}")
    return persons
