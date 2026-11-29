"""Associate slugified profile files with canonical roster identities."""

from __future__ import annotations

from collections.abc import Iterable

from lib.insights import InsightFile, strip_model_tag
from lib.people.linkedin.identity import extract_linkedin_id
from lib.people.model import Person
from lib.slugify import slugify
from lib.storage import get_storage


def persons_by_profile_slug(persons: Iterable[Person]) -> dict[str, Person]:
    """Index filename owners, rejecting empty or ambiguous storage slugs."""
    owners = {}
    for person in persons:
        slug = slugify(person.identifier)
        if not slug:
            raise ValueError(f"Empty profile filename slug for {person.display_name!r}")
        previous = owners.get(slug)
        if previous is not None and previous.identifier != person.identifier:
            raise ValueError(
                f"Profile filename collision: {previous.identifier!r} and "
                f"{person.identifier!r} both map to {slug!r}"
            )
        owners[slug] = person
    return owners


def validate_profile_identity(person: Person, content: str, *, path: str = "") -> None:
    """Check existing metadata without changing legacy bodies lacking a header."""
    for line in content.splitlines()[:3]:
        key, separator, value = line.partition(":")
        if separator and key.strip().lower() == "linkedin-id" and value.strip():
            identifier = extract_linkedin_id(value.strip())
            if not identifier or identifier != person.linkedin_id:
                raise ValueError(
                    f"Profile identity conflict in {path or 'profile metadata'}: "
                    f"{value.strip()!r} does not match {person.linkedin_id!r}"
                )


def read_person_profile(person: Person, insight: InsightFile) -> str:
    content = insight.content()
    validate_profile_identity(person, content, path=insight.path)
    return content


def validate_profile_destination(person: Person, insight: InsightFile) -> None:
    """Protect other model variants sharing the destination's filename slug."""
    persons_by_profile_slug([person])
    storage = get_storage()
    slug = slugify(person.identifier)
    for filename in storage.list(insight.directory, suffix=".md"):
        if strip_model_tag(filename) == slug:
            path = f"{insight.directory}/{filename}"
            validate_profile_identity(person, storage.read_text(path), path=path)
