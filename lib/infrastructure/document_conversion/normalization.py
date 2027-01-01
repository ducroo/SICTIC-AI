"""Provider-neutral repairs and filtering for converted document text."""

from __future__ import annotations

import re
import unicodedata


_PRIVATE_USE_DENSITY_THRESHOLD = 0.1
_PRESERVED_CONTROLS = {"\t", "\n"}
# A picture written into the text as a data address. Base64 may be wrapped over
# several lines, but only between brackets or quotes: without them, the next line
# can be ordinary text. Otherwise the address ends at the first space or line break.
_IMAGE_ADDRESS = (
    r"(?:"
    r"(?<=[(<\"'])data:image/[\w.+-]+(?:;[\w.=-]+)*;base64,(?:\r?\n)?"
    r"(?:[A-Za-z0-9+/]{40,}+[ \t]*\r?\n[ \t]*)+[A-Za-z0-9+/]*={0,2}"
    r"(?=[ \t]*(?:\r?\n)?[ \t]*[)>\"'])"
    r"|"
    r"data:image/[\w.+-]+(?:;[\w.=-]+)*,"
    # One plain SVG drawing: never beyond its own paragraph or into the next picture.
    r"(?:<svg\b(?:[^<>]*/>|(?:(?!\n\s*\n|<svg\b|data:image/).)*?</svg>))?"
    r"(?:[^\s()<>\"\[\]]+|\([^\s()<>]*\))*"
    r")"
)
_EMBEDDED_IMAGE = re.compile(_IMAGE_ADDRESS, re.IGNORECASE | re.DOTALL)
# Google Docs lists pictures at the end of its Markdown: [image1]: <data:image/...>
_EMBEDDED_IMAGE_DEFINITION = re.compile(
    r"^[ \t]*\[[^\]\n]+\]:[ \t]*<?" + _IMAGE_ADDRESS + r">?[ \t]*\n?",
    re.IGNORECASE | re.DOTALL | re.MULTILINE,
)


def has_dense_private_use_encoding(text: str) -> bool:
    """Return whether private-use glyphs indicate encoded body text."""
    if not text:
        return False
    private_use_count = sum(_is_private_use(ord(char)) for char in text)
    return private_use_count / len(text) >= _PRIVATE_USE_DENSITY_THRESHOLD


def remove_embedded_images(text: str) -> str:
    """Drop pictures that are part of the text, and keep their description."""
    return _EMBEDDED_IMAGE.sub("", _EMBEDDED_IMAGE_DEFINITION.sub("", text))


def requires_text_normalization(text: str) -> bool:
    """Return whether persisted extracted text is not in canonical form."""
    return (
        _EMBEDDED_IMAGE.search(text) is not None
        or "\r" in text
        or unicodedata.normalize("NFC", text) != text
        or any(_is_excluded(ord(char)) for char in text)
    )


def normalize_extracted_text(text: str) -> str:
    """Normalize text, drop embedded pictures and replace unsafe code points with spaces."""
    text = remove_embedded_images(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = unicodedata.normalize("NFC", text)
    if has_dense_private_use_encoding(text):
        raise ValueError(
            "High-density private-use character encoding requires OCR."
        )

    cleaned: list[str] = []
    replacing = False
    for char in text:
        if _is_excluded(ord(char)):
            if not replacing:
                cleaned.append(" ")
            replacing = True
            continue
        cleaned.append(char)
        replacing = False
    return "".join(cleaned)


def _is_private_use(codepoint: int) -> bool:
    return (
        0xE000 <= codepoint <= 0xF8FF
        or 0xF0000 <= codepoint <= 0xFFFFD
        or 0x100000 <= codepoint <= 0x10FFFD
    )


def _is_excluded(codepoint: int) -> bool:
    char = chr(codepoint)
    if char in _PRESERVED_CONTROLS:
        return False
    if (
        0x0000 <= codepoint <= 0x001F
        or 0x007F <= codepoint <= 0x009F
        or 0xD800 <= codepoint <= 0xDFFF
        or _is_private_use(codepoint)
        or 0xFDD0 <= codepoint <= 0xFDEF
    ):
        return True
    return codepoint & 0xFFFF in {0xFFFE, 0xFFFF}
