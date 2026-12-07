import re
import urllib.parse
import unicodedata


_WINDOWS_RESERVED_NAMES = {"con", "prn", "aux", "nul"} | {
    f"{prefix}{digit}"
    for prefix in ("com", "lpt")
    for digit in "123456789¹²³"
}


def slugify(text: str) -> str:
    """Return a lowercase, NFC-normalized filename stem, preserving Unicode.

    Decode URL escapes, retain letters, marks, numbers, hyphens and underscores,
    and replace other characters with hyphens. Extensions belong to the caller.
    Empty stems and Windows device names raise ValueError. Length is unrestricted.
    """
    if not text:
        raise ValueError("Empty filename stem")
    text = unicodedata.normalize("NFC", urllib.parse.unquote(str(text)).lower())
    text = "".join(
        character if character in "-_" or unicodedata.category(character)[0] in "LMN" else "-"
        for character in text
    )
    text = re.sub(r"-+", "-", text).strip("-")
    if not text:
        raise ValueError("Empty filename stem")
    if text in _WINDOWS_RESERVED_NAMES:
        raise ValueError(f"Reserved Windows filename stem: {text!r}")
    return text
