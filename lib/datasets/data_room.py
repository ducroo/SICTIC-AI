"""Read-only access for agents to the parsed documents of one startup.

An agent reads a startup's documents through DataRoom: it lists them with
their first words, reads them page by page and searches their text. Pages
longer than the reading limit are read in parts, so nothing is cut off.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from lib.datasets.page_markers import split_text_by_pages
from lib.datasets.paths import dataset_location
from lib.datasets.source import list_source_files, parsed_filepath
from lib.storage import get_storage


def split_into_parts(text: str, limit: int) -> list[str]:
    """Split text longer than the limit into parts of at most limit characters.

    Each cut is at the last line break before the limit, so table rows stay
    whole. A line longer than the limit is cut at a space, or else at the limit.
    """
    parts = []
    start = 0
    while len(text) - start > limit:
        end = start + limit
        cut = text.rfind("\n", start + 1, end + 1)
        if cut == -1:
            cut = text.rfind(" ", start + 1, end + 1)
        if cut == -1:
            cut = end
        parts.append(text[start:cut].rstrip())
        start = cut
        while text[start].isspace():
            start += 1
    parts.append(text[start:])
    return parts


class Section(NamedTuple):
    """A page of a document, or a part of a page that is longer than the reading limit.

    A document without page markers is one page with the page "n/a".
    """

    page: int | str
    # Number of this part and number of parts of the page; both 1 for a page that is not split.
    part: int
    part_count: int
    text: str

    def location(self) -> str:
        """Return where the section is, for example "page 4" or "page 4, part 2 of 3"."""
        if self.part_count == 1:
            return f"page {self.page}"
        return f"page {self.page}, part {self.part} of {self.part_count}"

    def read_arguments(self) -> str:
        """Return the read_document arguments that start reading at this section."""
        arguments = [f"first_page={self.page}"] if isinstance(self.page, int) else []
        if self.part > 1:
            arguments.append(f"part={self.part}")
        return " and ".join(arguments)


@dataclass
class DataRoom:
    """Read-only access to the current parsed documents of one startup."""

    startup_slug: str
    # Storage path of the parsed Markdown per source document path.
    parsed_paths: dict[str, str]
    # Most characters one read_document call returns.
    max_read_characters: int
    # Most matches one search_text call returns.
    max_search_results: int
    # Length of the text shown around a search match, in characters.
    excerpt_characters: int
    # Length of each document's first words in list_documents, in characters.
    preview_characters: int
    # Source folder the documents are limited to, for example "dealum/2026-10-29/"; empty for all.
    folder: str = ""
    documents_read: set[str] = field(default_factory=set)

    @classmethod
    def for_startup(
        cls,
        startup_slug: str,
        settings: dict[str, Any],
        folder: str | None = None,
    ) -> DataRoom:
        """Collect the current sources of the startup that have parsed text.

        Args:
            startup_slug: Canonical slug of the startup's dataset.
            settings: The agent settings with the reading and search limits.
            folder: Source folder relative to the startup's `datasets/` folder,
                for example "dealum/2026-10-29/"; only its documents are
                included. None includes all documents.
        """
        storage = get_storage()
        location = dataset_location(startup_slug)
        prefix = folder.strip("/") + "/" if folder else ""
        parsed_paths = {}
        for filename, _mtime in sorted(list_source_files(storage, location.raw_rel)):
            if not filename.startswith(prefix):
                continue
            path = parsed_filepath(location.parsed_rel, filename)
            if storage.exists(path):
                parsed_paths[filename] = path
        return cls(
            startup_slug=startup_slug,
            parsed_paths=parsed_paths,
            max_read_characters=settings["max_read_characters"],
            max_search_results=settings["max_search_results"],
            excerpt_characters=settings["search_excerpt_characters"],
            preview_characters=settings["document_preview_characters"],
            folder=prefix,
        )

    def _pages(self, document: str) -> list[tuple[int | str, str]]:
        return split_text_by_pages(get_storage().read_text(self.parsed_paths[document]))

    def _sections(self, document: str) -> list[Section]:
        """Return the document's pages, with pages longer than the reading limit split into parts."""
        sections = []
        for page, text in self._pages(document):
            parts = split_into_parts(text, self.max_read_characters)
            sections.extend(
                Section(page, number, len(parts), part_text)
                for number, part_text in enumerate(parts, start=1)
            )
        return sections

    def list_documents(self) -> str:
        lines = []
        for document in self.parsed_paths:
            pages = self._pages(document)
            numbered = [page for page, _text in pages if isinstance(page, int)]
            characters = sum(len(text) for _page, text in pages)
            page_info = f"pages {min(numbered)}-{max(numbered)}" if numbered else "no page numbers"
            first_words = self._first_words(pages)
            lines.append(
                f"- {document} ({page_info}, {characters} characters)"
                + (f": {first_words}" if first_words else "")
            )
        return "\n".join(lines) or "The data room contains no parsed documents."

    def _first_words(self, pages: list[tuple[int | str, str]]) -> str:
        """Return the start of a document's text without markup, so the agent sees its language."""
        text = " ".join(page_text for _page, page_text in pages)
        # Conversion comments such as <!-- image -->, headings and table lines.
        text = re.sub(r"<!--.*?-->", " ", text, flags=re.DOTALL)
        text = re.sub(r"[#|*]+|-{3,}", " ", text)
        text = " ".join(text.split())
        if len(text) <= self.preview_characters:
            return text
        return text[: self.preview_characters] + "…"

    def read_document(
        self,
        document: str,
        first_page: int | None = None,
        last_page: int | None = None,
        part: int | None = None,
    ) -> str:
        """Return the requested pages up to the reading limit, saying where to continue.

        `part` is the part of the first requested page to start with, for a page
        or a document without page markers that is longer than the limit.
        """
        if document not in self.parsed_paths:
            return f"Unknown document: {document!r}. Use a path from list_documents."
        self.documents_read.add(document)
        sections = []
        for section in self._sections(document):
            if isinstance(section.page, int):
                if first_page is not None and section.page < first_page:
                    continue
                if last_page is not None and section.page > last_page:
                    continue
            sections.append(section)
        if not sections:
            return f"{document} has no text on the requested pages."
        if part is not None and part > 1:
            start = sections[0]
            if part > start.part_count:
                parts = "1 part" if start.part_count == 1 else f"{start.part_count} parts"
                return f"{document}, page {start.page} has {parts}, so there is no part {part}."
            sections = [
                section for section in sections
                if section.page != start.page or section.part >= part
            ]
        output, length = [], 0
        for section in sections:
            block = f"## {document}, {section.location()}\n\n{section.text}"
            if output and length + len(block) > self.max_read_characters:
                output.append(
                    f"[Stopped before {section.location()} to stay within the reading limit. "
                    f"Call read_document with {section.read_arguments()} to continue.]"
                )
                break
            output.append(block)
            length += len(block)
        return "\n\n".join(output)

    def search_text(self, pattern: str) -> str:
        try:
            expression = re.compile(pattern, re.IGNORECASE)
        except re.error:
            expression = re.compile(re.escape(pattern), re.IGNORECASE)
        half = self.excerpt_characters // 2
        matches = []
        for document in self.parsed_paths:
            for section in self._sections(document):
                text = section.text
                for match in expression.finditer(text):
                    excerpt = " ".join(text[max(0, match.start() - half): match.end() + half].split())
                    matches.append(f"- {document}, {section.location()}: …{excerpt}…")
                    if len(matches) > self.max_search_results:
                        return "\n".join(matches[: self.max_search_results]) + (
                            "\n[More matches exist; use a more specific pattern.]"
                        )
        return "\n".join(matches) or f"No matches for {pattern!r}."
