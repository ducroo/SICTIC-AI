from typing import Any, Awaitable, Callable, List, Optional

from lib.insights import InsightFile, select_insights
from lib.infrastructure.logging import get_logger
from lib.people.discovery import persons_in_dataset
from lib.people.model import Person, normalize_email_addresses
from lib.people.linkedin import extract_linkedin_id
from lib.people.profiles import persons_by_profile_slug, read_person_profile
from lib.slugify import slugify
from skills.ranking.ranking_rationale import ranking_rationale
from skills.ranking.ranking_top_k import ranking_top_k

logger = get_logger(__name__)

RankingEngine = Callable[..., Awaitable[tuple[List[dict[str, Any]], int]]]


def _person_reference(value: str, members: List[Person]) -> Person:
    value = value.strip()
    emails = normalize_email_addresses(value)
    if emails:
        return Person(email_addresses=emails)

    normalized = extract_linkedin_id(value)
    exact_linkedin = next(
        (member for member in members if member.linkedin_id == normalized),
        None,
    )
    if exact_linkedin:
        return Person(linkedin_id=normalized)
    return Person(full_name=value)


def _resolve_person(
    value: str,
    members: List[Person],
    *,
    threshold: int = 85,
) -> Optional[Person]:
    reference = _person_reference(value, members)
    return reference.find_best_match(members, threshold=threshold)


def _resolve_members(
    members: List[Person],
    candidates: Optional[List[str]],
    optout: Optional[List[str]],
) -> List[Person]:
    if candidates:
        selected: List[Person] = []
        missing_candidates = []
        for value in candidates:
            matched = _resolve_person(value, members)
            if matched is None:
                missing_candidates.append(value)
            elif matched not in selected:
                selected.append(matched)

        if missing_candidates:
            message = (
                "The following requested candidates could not be matched to "
                f"sictic-members: {', '.join(missing_candidates)}"
            )
            logger.error(message)
            raise ValueError(message)
    else:
        selected = list(members)

    if optout:
        excluded_identifiers = set()
        missing_optouts = []
        for value in optout:
            matched = _resolve_person(value, members)
            if matched is None:
                missing_optouts.append(value)
            else:
                excluded_identifiers.add(matched.identifier)

        if missing_optouts:
            logger.warning(
                "The following opt-outs could not be matched to sictic-members: %s",
                ", ".join(missing_optouts),
            )
        selected = [
            person for person in selected
            if person.identifier not in excluded_identifiers
        ]

    return selected


def _markdown_table_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ").strip()


def render_person_ranking(rows: List[dict[str, Any]]) -> str:
    lines = [
        "## Top Candidates",
        "",
        "| Rank | Full Name | Email Addresses | LinkedIn ID | Rationale |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for row in rows:
        lines.append(
            f"| {row['rank']} | "
            f"{_markdown_table_cell(row['full_name'])} | "
            f"{_markdown_table_cell(', '.join(row['email_addresses']))} | "
            f"{_markdown_table_cell(row['linkedin_id'])} | "
            f"{_markdown_table_cell(row['rationale'])} |"
        )
    return "\n".join(lines) + "\n"


def load_person_profiles(
    source_dossiers: Optional[List[str]] = None,
    skill: str = "person_profile",
    candidates: Optional[List[str]] = None,
    optout: Optional[List[str]] = None,
    member_dossier: str = "sictic-members",
) -> tuple[dict[str, Person], dict[str, str]]:
    """Return the selected members and the profile texts to rank, by LinkedIn ID."""
    if source_dossiers is None:
        source_dossiers = [member_dossier]
    members = persons_in_dataset(member_dossier)
    if not members:
        raise RuntimeError(f"No persons found in member dataset '{member_dossier}'.")

    owners = persons_by_profile_slug(person for person in members if person.linkedin_id)
    selected_members = _resolve_members(members, candidates, optout)
    members_by_linkedin = {
        person.linkedin_id: person
        for person in selected_members
        if person.linkedin_id
    }
    skipped_without_linkedin = [
        person.display_name
        for person in selected_members
        if not person.linkedin_id
    ]
    if skipped_without_linkedin:
        logger.warning(
            "Skipping %d selected members without LinkedIn IDs: %s",
            len(skipped_without_linkedin),
            ", ".join(skipped_without_linkedin),
        )
    if not members_by_linkedin:
        raise RuntimeError("No selected members have LinkedIn IDs for profile ranking.")

    profiles = select_insights(source_dossiers, skill)
    profile_text_by_id: dict[str, str] = {}
    profile_files_by_id: dict[str, InsightFile] = {}
    for profile in profiles:
        file_identifier = profile.identifier
        if not file_identifier:
            logger.warning("Skipping profile without an identifier: %s", profile.path)
            continue
        person = owners.get(slugify(file_identifier))
        if person is None or person.linkedin_id not in members_by_linkedin:
            continue
        linkedin_id = person.linkedin_id
        if linkedin_id in profile_files_by_id:
            raise ValueError(
                f"Multiple selected profiles found for '{linkedin_id}': "
                f"{profile_files_by_id[linkedin_id].path}, {profile.path}"
            )
        profile_files_by_id[linkedin_id] = profile

    for linkedin_id, profile in profile_files_by_id.items():
        profile_text_by_id[linkedin_id] = read_person_profile(members_by_linkedin[linkedin_id], profile)

    if not profile_text_by_id:
        raise RuntimeError(
            "No profile documents remained after matching selected insights to "
            "the selected sictic-members roster."
        )

    if candidates:
        missing_profiles = [
            person.display_name
            for person in selected_members
            if person.linkedin_id not in profile_text_by_id
        ]
        if missing_profiles:
            raise ValueError(
                "The following requested candidates have no searchable profile: "
                + ", ".join(missing_profiles)
            )
    return members_by_linkedin, profile_text_by_id


async def rank_person_rows(
    source_dossiers: Optional[List[str]] = None,
    skill: str = "person_profile",
    objective: str = "",
    candidates: Optional[List[str]] = None,
    optout: Optional[List[str]] = None,
    top_k: int = 16,
    member_dossier: str = "sictic-members",
    engine: Optional[RankingEngine] = None,
) -> List[dict[str, Any]]:
    """Rank member profiles, by default with ranking_top_k, and return structured rows."""
    members_by_linkedin, profile_text_by_id = load_person_profiles(
        source_dossiers, skill, candidates, optout, member_dossier,
    )
    logger.info(
        "Starting the ranking with %d candidates (target top_k: %d).",
        len(profile_text_by_id),
        top_k,
    )
    ranked_items, actual_top_k = await (engine or ranking_top_k)(
        objective=objective,
        all_profiles=profile_text_by_id,
        top_k=top_k,
    )
    logger.info(
        "Starting ranking_rationale with top %d out of %d ranked candidates.",
        actual_top_k,
        len(ranked_items),
    )
    augmented_items = await ranking_rationale(
        ranked_items=ranked_items,
        objective=objective,
    )

    rows = []
    for item in augmented_items:
        person = members_by_linkedin[item["id"]]
        rows.append(
            {
                "rank": item.get("rank", len(rows) + 1),
                "full_name": person.display_name,
                "email_addresses": list(person.email_addresses),
                "linkedin_id": person.linkedin_id,
                "rationale": item.get("rationale", ""),
            }
        )
    return rows


async def ranking_persons(
    source_dossiers: Optional[List[str]] = None,
    skill: str = "person_profile",
    objective: str = "",
    candidates: Optional[List[str]] = None,
    optout: Optional[List[str]] = None,
    top_k: int = 16,
    member_dossier: str = "sictic-members",
    engine: Optional[RankingEngine] = None,
) -> str:
    """Rank member profiles and return a Markdown report."""
    rows = await rank_person_rows(
        source_dossiers=source_dossiers,
        skill=skill,
        objective=objective,
        candidates=candidates,
        optout=optout,
        top_k=top_k,
        member_dossier=member_dossier,
        engine=engine,
    )
    result = render_person_ranking(rows)
    logger.info("[%s] ranking_persons complete.", slugify(skill))
    return result
