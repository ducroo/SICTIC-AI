"""LinkedIn identity normalization and result classification."""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import unquote, urlsplit

from lib.linkedin_ids import normalize_linkedin_id


PROFILE_URL = re.compile(
    r"(?<![\w.-])(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/(?:in|pub)/[\w%\-]+",
    re.IGNORECASE,
)


def sanitize_name(name: str) -> str:
    if not name:
        return ""
    clean = "".join(character for character in name
                    if not unicodedata.category(character).startswith(("So", "C")))
    return re.sub(r"\s+", " ", clean).strip()


def profile_full_name(payload: dict) -> str:
    """Extract the structured profile name using the resolver's name policy."""
    raw_name = str(payload.get("fullName") or "").strip()
    if not raw_name:
        raw_name = " ".join(str(value).strip() for value in
                            (payload.get("firstName", ""), payload.get("lastName", "")) if value)
    return sanitize_name(raw_name) or raw_name


def profile_linkedin_id(payload: dict) -> str:
    source = (payload.get("publicIdentifier", "") or payload.get("url", "")
              or payload.get("linkedinUrl", "") or payload.get("profileUrl", "") or payload.get("inputUrl", "")
              or payload.get("linkedin_id", ""))
    return extract_linkedin_id(source)


def profile_requested_id(payload: dict) -> str | None:
    """Return the provider's echoed request ID; None means no provenance field.

    A present but unusable originalQuery returns an empty string, so callers
    cannot silently fall back to another requested person's publicIdentifier.
    """
    if "originalQuery" not in payload:
        return None
    query = payload["originalQuery"]
    if isinstance(query, dict):
        # Older Apify exports used query instead of url. Reject conflicting evidence.
        if "url" in query and "query" in query:
            if _personal_url_id(query["url"]) != _personal_url_id(query["query"]):
                return ""
        query = query.get("url", query.get("query"))
    return _personal_url_id(query)


def _personal_url_id(url: object) -> str:
    if not isinstance(url, str):
        return ""
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not (host == "linkedin.com" or host.endswith(".linkedin.com")):
        return ""
    if not parsed.path.startswith(("/in/", "/pub/")):
        return ""
    return extract_linkedin_id(url)


def profile_redirect(payload: dict) -> tuple[str, str] | None:
    """Return the provider's explicitly evidenced old and current handles."""
    requested = profile_requested_id(payload)
    public_id = payload.get("publicIdentifier")
    if requested and isinstance(public_id, str):
        current = extract_linkedin_id(public_id)
        if current and current != requested:
            return requested, current
    return None


def extract_linkedin_ids(text: str) -> list[str]:
    """Extract explicit personal profile URLs, excluding company URLs."""
    return list(dict.fromkeys(extract_linkedin_id(match.group()) for match in PROFILE_URL.finditer(text)))


def is_linkedin_document(filename: str) -> bool:
    """Recognize profiles in the dataset's canonical LinkedIn source directory."""
    return filename.replace("\\", "/").startswith("linkedin/")


def extract_linkedin_id(value: str) -> str:
    if not value:
        return ""
    clean = value.split("?", 1)[0].split("#", 1)[0].strip().strip("/")
    match = re.search(
        r"linkedin\.com/(?:in|pub)/([^/]+)",
        clean,
        re.IGNORECASE,
    )
    identifier = unquote(match.group(1) if match else clean)
    if identifier in {".", ".."} or re.search(r"[\s/\\\x00-\x1f]", identifier):
        return ""
    return normalize_linkedin_id(identifier)


def linkedin_profile_not_found(payload: dict) -> bool:
    """Return true only when a result explicitly says the profile is absent."""
    if payload.get("not_found") is True:
        return True
    status_code = payload.get("statusCode") or payload.get("status_code")
    if status_code == 404:
        return True
    error = str(payload.get("error") or "").casefold()
    return any(marker in error for marker in ("not found", "does not exist"))
