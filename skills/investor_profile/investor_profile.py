from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import List

from lib.insights import InsightFile, InsightResult, strip_model_tag
from lib.infrastructure.logging import get_logger
from lib.people.model import Person
from lib.people.linkedin import extract_linkedin_id
from lib.people.profiles import (
    persons_by_profile_slug, read_person_profile, validate_profile_destination,
    validate_profile_identity,
)
from lib.slugify import slugify
from lib.storage import get_storage
from lib.datasets.paths import dataset_insights_path, dataset_raw_path

logger = get_logger(__name__)


@dataclass(frozen=True)
class InvestorProfileResult:
    source_dataset: str
    person_profiles: int = 0
    written: int = 0
    unchanged: int = 0
    skipped: int = 0
    missing_track_records: int = 0
    insights: InsightResult = field(default_factory=list)


def _compose_investor_profile(person_profile: str, track_record: str | None) -> str:
    track_record_content = (
        track_record.strip()
        if track_record and track_record.strip()
        else "No investment track record available, likely has not invested before."
    )
    return (
        person_profile.rstrip()
        + "\n\n## Investment Track Record and Preferences\n\n"
        + track_record_content
        + "\n"
    )


async def _investor_profile_result(
    source_dataset: str = "sictic-members",
    names: list[str] | None = None,
) -> InvestorProfileResult:
    """Build investor profiles by appending manual track records to person profiles."""
    dataset_slug = slugify(source_dataset)
    storage = get_storage()
    person_profile_dir = f"{dataset_insights_path(dataset_slug)}/person-profile"
    track_record_dir = f"{dataset_raw_path(dataset_slug)}/track-record"

    if not storage.exists(person_profile_dir):
        raise RuntimeError(
            f"Person profile directory not found: {person_profile_dir}"
        )

    from lib.people.discovery import persons_in_dataset

    members = persons_in_dataset(dataset_slug)
    owners = persons_by_profile_slug(person for person in members if person.linkedin_id)
    if names is None:
        selected_members = members
    else:
        selected_members = []
        for name in names:
            matched = Person(full_name=name).find_best_match(members)
            if matched is None:
                logger.warning(f"[{dataset_slug}] No member found for investor '{name}'.")
                continue
            if matched not in selected_members:
                selected_members.append(matched)

    member_ids = {member.linkedin_id for member in selected_members if member.linkedin_id}
    filenames = [
        filename
        for filename in storage.list(person_profile_dir, suffix=".md")
        if strip_model_tag(filename) in owners
        and owners[strip_model_tag(filename)].linkedin_id in member_ids
    ]
    written = 0
    unchanged = 0
    skipped = 0
    missing_track_records = 0
    insights: InsightResult = []
    failures: list[str] = []

    for filename in filenames:
        stem = PurePosixPath(filename).stem
        file_identifier = strip_model_tag(filename)
        if not file_identifier or file_identifier == stem:
            logger.warning(f"[{dataset_slug}] Skipping malformed person profile filename: {filename}")
            skipped += 1
            continue

        source_path = f"{person_profile_dir}/{filename}"
        person = owners[file_identifier]
        linkedin_id = person.linkedin_id
        track_record_path = f"{track_record_dir}/{slugify(linkedin_id)}.md"
        source_model = stem[len(file_identifier) + 1 :]
        insight = InsightFile(
            dataset=dataset_slug,
            skill="investor_profile",
            model=source_model,
            identifier=linkedin_id,
            subdir=True,
            config_key="compose person profile with investment track record",
        )

        try:
            person_profile_content = storage.read_text(source_path)
            validate_profile_identity(person, person_profile_content, path=source_path)
            validate_profile_destination(person, insight)
            track_record_content = (
                storage.read_text(track_record_path)
                if storage.exists(track_record_path)
                else None
            )
            if track_record_content is None:
                missing_track_records += 1

            content = _compose_investor_profile(
                person_profile_content,
                track_record_content,
            )
            if insight.exists() and insight.content() == content:
                unchanged += 1
                insights.append(insight)
                continue

            insight.save(content)
            written += 1
            insights.append(insight)
        except Exception as error:
            logger.exception(
                "[%s] Failed to build investor profile from %s",
                dataset_slug,
                filename,
            )
            skipped += 1
            failures.append(f"{filename}: {error}")

    logger.info(
        f"[{dataset_slug}] Investor profiles complete: "
        f"{written} written, {unchanged} unchanged, {skipped} skipped."
    )
    if failures:
        raise RuntimeError(
            f"Failed to build {len(failures)} investor profile(s): "
            + "; ".join(failures)
        )
    return InvestorProfileResult(
        source_dataset=dataset_slug,
        person_profiles=len(filenames),
        written=written,
        unchanged=unchanged,
        skipped=skipped,
        missing_track_records=missing_track_records,
        insights=insights,
    )


async def investor_profile(
    source_dataset: str = "sictic-members",
    names: list[str] | None = None,
) -> InsightResult:
    """Build investor profiles and return their managed insight artifacts."""
    result = await _investor_profile_result(source_dataset, names=names)
    return result.insights


def read_investor_profiles(
    source_dataset: str,
    names: List[str],
) -> dict[str, str]:
    """Read the preferred investor-profile model for each requested person."""
    dataset_slug = slugify(source_dataset)
    storage = get_storage()
    profile_dir = f"{dataset_insights_path(dataset_slug)}/investor-profile"
    if not storage.exists(profile_dir):
        return {}

    from lib.people.discovery import persons_in_dataset

    discovered = persons_in_dataset(dataset_slug)
    persons_by_profile_slug(person for person in discovered if person.linkedin_id)
    results: dict[str, str] = {}
    for name in names:
        matched = Person(full_name=name, linkedin_id=extract_linkedin_id(name)).find_best_match(discovered)
        if matched is None:
            matched = Person(full_name=name).find_best_match(discovered)
        if matched is None or not matched.linkedin_id:
            logger.warning(f"[{dataset_slug}] No LinkedIn ID found for investor '{name}'.")
            continue

        selected = InsightFile(
            dataset=dataset_slug,
            skill="investor_profile",
            model="manual",
            identifier=matched.linkedin_id,
            subdir=True,
        ).find(selection="any")
        if selected is None:
            logger.warning(f"[{dataset_slug}] No investor profile found for '{name}'.")
            continue
        results[name] = read_person_profile(matched, selected)

    return results
