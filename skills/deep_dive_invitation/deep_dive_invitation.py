"""Prepare a review-only deep-dive invitation as a managed Markdown insight."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
import json
from pathlib import PurePosixPath
import re

from lib.infrastructure.ai_text_generation import Review, generate_json
from lib.infrastructure.configuration import config_cache_key, load_repository_config
from lib.infrastructure.logging import get_logger
from lib.datasets.paths import find_dataset_location
from lib.insights import InsightFile, InsightResult
from lib.model_config import llm_model
from lib.people import Person, markdown_table_to_person_objects
from lib.startups.identity import canonical_startup_slug
from lib.storage import get_storage
from skills.dealum_import.dealum_import import dealum_import
from skills.expert_search.expert_search import expert_search
from skills.member_preferences.member_preferences import (
    member_preferences,
    preferences_for,
)
from skills.startup_profile.startup_profile import startup_profile

logger = get_logger(__name__)

_CONTACT_RE = re.compile(r"^\s*(.*?)\s*<\s*([^<>]+)\s*>\s*$")
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
_MARKDOWN_HARD_BREAK = "  "


@dataclass
class RecipientResolution:
    role: str
    person: Person
    source: str
    reference_email: str
    selected_email: str
    status: str


def parse_people_csv(value: str | None) -> list[Person]:
    """Parse comma-separated ``Name <email>``, email-only, or name-only entries."""
    if not value:
        return []
    people: list[Person] = []
    for entry in (part.strip() for part in value.split(",")):
        if not entry:
            continue
        match = _CONTACT_RE.match(entry)
        if match:
            name, email = match.groups()
            if not _EMAIL_RE.match(email.strip()):
                raise ValueError(f"Invalid email address in recipient entry: {entry!r}")
            people.append(Person(full_name=name.strip(), email_addresses=[email]))
        elif _EMAIL_RE.match(entry):
            people.append(Person(email_addresses=[entry]))
        else:
            people.append(Person(full_name=entry))
    return people


def _person_snapshot(person: Person) -> dict[str, object]:
    return {
        "full_name": person.full_name,
        "linkedin_id": person.linkedin_id,
        "email_addresses": list(person.email_addresses),
        "member_preferences": dict(preferences_for(person)),
    }


def _preferred_member_email(person: Person) -> str:
    for domain in ("investor.sictic.ch", "sictic.ch"):
        found = next(
            (
                email
                for email in person.email_addresses
                if email.rsplit("@", 1)[-1].lower() == domain
            ),
            "",
        )
        if found:
            return found
    return person.email_addresses[0] if person.email_addresses else ""


def _exact_member_matches(reference: Person, members: list[Person]) -> list[Person]:
    if reference.email_addresses:
        emails = set(reference.email_addresses)
        matches = [person for person in members if emails & set(person.email_addresses)]
        if matches:
            return matches
    if reference.linkedin_id:
        matches = [
            person for person in members if person.linkedin_id == reference.linkedin_id
        ]
        if matches:
            return matches
    normalized_name = " ".join(reference.full_name.casefold().split())
    if normalized_name:
        return [
            person
            for person in members
            if " ".join(person.full_name.casefold().split()) == normalized_name
        ]
    return []


def _reconcile_investors(
    supplied: list[Person],
    members: list[Person],
) -> tuple[list[RecipientResolution], list[str], list[str]]:
    resolutions: list[RecipientResolution] = []
    action_notices: list[str] = []
    informational_notices: list[str] = []
    for supplied_person in _merge_people([], supplied):
        reference_email = (
            supplied_person.email_addresses[0] if supplied_person.email_addresses else ""
        )
        matches = _exact_member_matches(supplied_person, members)
        person = Person(
            full_name=supplied_person.full_name,
            linkedin_id=supplied_person.linkedin_id,
            email_addresses=list(supplied_person.email_addresses),
            adhoc_data=dict(supplied_person.adhoc_data),
        )
        if len(matches) == 1:
            member = matches[0]
            person.merge(member)
            selected_email = reference_email or _preferred_member_email(member)
            source = "Joëlle + sictic-members"
            status = "matched"
        elif len(matches) > 1:
            selected_email = reference_email
            source = "Joëlle"
            status = "ambiguous member match"
            action_notices.append(
                f"Ambiguous member match for {person.display_name}; the supplied "
                "address remains in Cc. Verify the recipient."
            )
        else:
            selected_email = reference_email
            source = "Joëlle"
            status = "unmatched"
            informational_notices.append(
                f"Interested investor {person.display_name} was not matched in "
                "sictic-members. Verify the recipient."
            )

        if not selected_email:
            action_notices.append(
                f"Interested investor {person.display_name} has no email address; "
                "they are omitted from Cc until one is inserted."
            )
            status = f"{status}; missing email"
        resolutions.append(
            RecipientResolution(
                role="Interested investor",
                person=person,
                source=source,
                reference_email=reference_email,
                selected_email=selected_email,
                status=status,
            )
        )
    return resolutions, action_notices, informational_notices


def _merge_people(primary: list[Person], additions: list[Person]) -> list[Person]:
    merged = list(primary)
    for addition in additions:
        exact_matches = _exact_member_matches(addition, merged)
        match = exact_matches[0] if len(exact_matches) == 1 else None
        if match:
            match.merge(addition)
        else:
            merged.append(addition)
    return merged


def _dealum_contact(application_path: str | None) -> Person | None:
    if not application_path:
        return None
    raw_path = str(PurePosixPath(application_path).with_name("application.raw.json"))
    storage = get_storage()
    if not storage.exists(raw_path):
        return None
    application = json.loads(storage.read_text(raw_path))
    contact = application.get("contact") or {}
    name = " ".join(
        part.strip()
        for part in (contact.get("firstName") or "", contact.get("lastName") or "")
        if part.strip()
    )
    email = contact.get("email") or ""
    return Person(full_name=name, email_addresses=[email] if email else [])


def _founder_resolutions(
    supplied: list[Person],
    dealum_contact: Person | None,
) -> tuple[list[RecipientResolution], list[str]]:
    founders = _merge_people(supplied, [dealum_contact] if dealum_contact else [])
    resolutions: list[RecipientResolution] = []
    notices: list[str] = []
    if not founders:
        founders = [Person()]
    for founder in founders:
        email = founder.email_addresses[0] if founder.email_addresses else ""
        if not email:
            notices.append(
                f"Founder {founder.display_name or '(name unavailable)'} has no email; "
                "insert it before sending."
            )
        source = "Joëlle"
        if dealum_contact and _exact_member_matches(dealum_contact, [founder]):
            source = "Joëlle + Dealum" if supplied else "Dealum"
        resolutions.append(
            RecipientResolution(
                role="Founder",
                person=founder,
                source=source,
                reference_email=email,
                selected_email=email or "<insert founder email here>",
                status="ready" if email else "missing email",
            )
        )
    return resolutions, notices


def _expert_exclusions(
    members: list[Person],
    preference_key: str,
) -> list[str]:
    preference_exclusions: list[str] = []
    for member in members:
        if preferences_for(member).get(preference_key, "standard") == "none":
            preference_exclusions.append(member.identifier)
    return sorted(set(preference_exclusions))


def _select_experts(
    markdown: str,
    *,
    startup_slug: str,
    members: list[Person],
    investor_resolutions: list[RecipientResolution],
    preference_key: str,
    limit: int,
) -> list[Person]:
    ranked = markdown_table_to_person_objects(
        markdown,
        tag=f"expert_search:{startup_slug}",
    )
    occupied = {
        resolution.selected_email.lower()
        for resolution in investor_resolutions
        if resolution.selected_email
    }
    cc_member_ids = {
        member.identifier
        for resolution in investor_resolutions
        if resolution.selected_email
        for member in _exact_member_matches(resolution.person, members)
    }
    selected: list[Person] = []
    for candidate in ranked:
        matches = _exact_member_matches(candidate, members)
        if len(matches) != 1:
            continue
        member = matches[0]
        if member.identifier in cc_member_ids:
            continue
        candidate.merge(member)
        if preferences_for(member).get(preference_key, "standard") == "none":
            continue
        email = _preferred_member_email(candidate)
        if not email or email.lower() in occupied:
            continue
        candidate.email_addresses = [email] + [
            value for value in candidate.email_addresses if value != email
        ]
        selected.append(candidate)
        occupied.add(email.lower())
        if len(selected) >= limit:
            break
    return selected


def _escape_cell(value: str) -> str:
    return value.replace("|", r"\|").replace("\n", " ").strip()


def _linkedin_url(person: Person) -> str:
    return f"https://www.linkedin.com/in/{person.linkedin_id}" if person.linkedin_id else ""


def _investor_table(resolutions: list[RecipientResolution]) -> str:
    lines = [
        "| Full Name | Email Address | LinkedIn Profile |",
        "|---|---|---|",
    ]
    if not resolutions:
        lines.append("| — | — | — |")
    for resolution in resolutions:
        email = resolution.selected_email or "<insert email here>"
        email_cell = f"[{email}](mailto:{email})" if resolution.selected_email else email
        linkedin_url = _linkedin_url(resolution.person)
        linkedin = f"[LinkedIn]({linkedin_url})" if linkedin_url else "—"
        lines.append(
            f"| {_escape_cell(resolution.person.display_name)} | "
            f"{_escape_cell(email_cell)} | {linkedin} |"
        )
    return "\n".join(lines)


def _reconciliation_table(
    founders: list[RecipientResolution],
    investors: list[RecipientResolution],
) -> str:
    lines = [
        "| Role | Name | Source | Reference email | Selected email | LinkedIn ID | Status |",
        "|---|---|---|---|---|---|---|",
    ]
    for item in founders + investors:
        lines.append(
            "| " + " | ".join(
                _escape_cell(value)
                for value in (
                    item.role,
                    item.person.display_name,
                    item.source,
                    item.reference_email,
                    item.selected_email,
                    item.person.linkedin_id,
                    item.status,
                )
            ) + " |"
        )
    return "\n".join(lines)


def _recipient_header(
    label: str,
    recipients: list[tuple[Person, str]],
) -> list[str]:
    """Render email-only copyable lines with commas and Markdown hard breaks."""
    lines = [f"{label}:{_MARKDOWN_HARD_BREAK}"]
    lines.extend(
        f"{email},{_MARKDOWN_HARD_BREAK}"
        for _person, email in recipients
    )
    return lines


def _render_review_notices(actions: list[str], information: list[str]) -> str:
    return "\n".join([
        "# Review notices",
        "",
        "## Action required before sending",
        "",
        *(f"- {notice}" for notice in actions),
        *([] if actions else ["- None."]),
        "",
        "## Informational",
        "",
        *(f"- {notice}" for notice in information),
        *([] if information else ["- None."]),
        "",
        "",
    ])


def _review_additions(
    output: dict | list,
    *,
    existing_notices: list[str],
) -> Review[dict | list]:
    """Normalize findings and omit repeated messages across both categories."""
    seen = {" ".join(notice.split()).casefold() for notice in existing_notices}
    accepted = {}
    for category in ("additional_actions", "additional_information"):
        accepted[category] = []
        for finding in output[category]:
            message = " ".join(finding["message"].split())
            key = message.casefold()
            if key in seen:
                continue
            seen.add(key)
            accepted[category].append({
                "message": message,
                "evidence": " ".join(finding["evidence"].split()),
            })
    return Review(accepted)


async def deep_dive_invitation(
    startup: str,
    founders: list[Person] | None = None,
    investors: list[Person] | None = None,
    *,
    force_refresh: bool = False,
) -> InsightResult:
    """Create and save a review-only deep-dive invitation Markdown draft."""
    supplied_founders = founders or []
    supplied_investors = investors or []
    # Reconciliation can merge into supplied Person objects; retain the inputs
    # as received for both freshness and the final review.
    supplied_contacts = {
        "founders": [_person_snapshot(person) for person in supplied_founders],
        "investors": [_person_snapshot(person) for person in supplied_investors],
    }
    config = load_repository_config("deep_dive_invitation")
    template = config["email_template"]
    settings = config["settings"]

    startup_slug = canonical_startup_slug(startup)
    cache_key = config_cache_key(
        config,
        supplied_contacts["founders"],
        supplied_contacts["investors"],
    )
    insight = InsightFile(
        dataset=startup_slug,
        skill="deep_dive_invitation",
        model=llm_model(),
        source_datasets=[startup_slug, "sictic-members"],
        config_key=cache_key,
    )
    if find_dataset_location(startup_slug) is not None:
        if reusable := insight.find(selection="manual" if force_refresh else "reusable"):
            return [reusable]

    dealum = await dealum_import(startup)
    # A Dealum application code can resolve to a different dataset slug.
    # Check that dataset before running the remaining dependencies.
    if dealum.dataset_slug != startup_slug:
        insight.dataset = dealum.dataset_slug
        insight.source_datasets = [dealum.dataset_slug, "sictic-members"]
        if reusable := insight.find(selection="manual" if force_refresh else "reusable"):
            return [reusable]
    startup_slug = dealum.dataset_slug
    startup_profiles = await startup_profile(startup_slug)

    members = member_preferences("sictic-members")
    dealum_contact = _dealum_contact(dealum.application_path)
    founder_resolutions, founder_notices = _founder_resolutions(
        supplied_founders,
        dealum_contact,
    )
    (
        investor_resolutions,
        investor_action_notices,
        investor_informational_notices,
    ) = _reconcile_investors(
        supplied_investors,
        members,
    )

    preference_key = settings["preference_key"]
    preference_exclusions = _expert_exclusions(
        members,
        preference_key,
    )
    [expert_insight] = await expert_search(
        startup_slug,
        exclude_experts=preference_exclusions,
        top_k=settings["expert_search_candidates"],
    )
    expert_content = expert_insight.content()
    experts = _select_experts(
        expert_content,
        startup_slug=startup_slug,
        members=members,
        investor_resolutions=investor_resolutions,
        preference_key=preference_key,
        limit=settings["max_experts"],
    )

    action_notices = [*founder_notices, *investor_action_notices]
    informational_notices = list(investor_informational_notices)
    if supplied_investors:
        informational_notices.insert(
            0,
            "Automatic extraction of interested investors from Dealum is not "
            "configured. This draft uses manually supplied Funding-tab information. "
            "Verify the Cc recipients against Dealum before sending.",
        )
    else:
        action_notices.insert(
            0,
            "Automatic extraction of interested investors from Dealum is not "
            "configured, and no interested investors were supplied. Check the "
            "Funding tab and complete the Cc recipients before sending.",
        )

    to_addresses = list(dict.fromkeys(
        item.selected_email for item in founder_resolutions
    ))
    cc_addresses = list(dict.fromkeys(
        item.selected_email for item in investor_resolutions if item.selected_email
    ))
    occupied = {
        address.lower()
        for address in to_addresses + cc_addresses
        if "@" in address
    }
    bcc_people = [
        expert
        for expert in experts
        if expert.email_addresses and expert.email_addresses[0].lower() not in occupied
    ]
    bcc_addresses = [expert.email_addresses[0] for expert in bcc_people]

    body = template
    body = body.replace("{{investor_table}}", _investor_table(investor_resolutions))
    body = body.replace("{{dealum_url}}", dealum.dealum_url or "<insert Dealum link here>")

    content = "\n".join(
        [
            "## Recipient reconciliation",
            "",
            _reconciliation_table(founder_resolutions, investor_resolutions),
            "",
            "- Member preference opt-outs excluded from expert search: "
            f"{len(preference_exclusions)}",
            f"- Interested investors with an email in Cc: {len(cc_addresses)}",
            f"- Usable experts selected for Bcc: {len(bcc_addresses)}",
            "",
            "# Email draft",
            "",
            f"From:{_MARKDOWN_HARD_BREAK}",
            settings["from_address"],
            "",
            *_recipient_header(
                "To",
                [
                    (item.person, item.selected_email)
                    for item in founder_resolutions
                ],
            ),
            "",
            *_recipient_header(
                "Cc",
                [
                    (item.person, item.selected_email)
                    for item in investor_resolutions
                    if item.selected_email
                ],
            ),
            "",
            *_recipient_header(
                "Bcc",
                [(expert, expert.email_addresses[0]) for expert in bcc_people],
            ),
            "",
            f"Subject:{_MARKDOWN_HARD_BREAK}",
            f"{dealum.dealum_name or startup}: Investor Interests",
            "",
            body.strip(),
            "",
        ]
    )
    review_input = {
        "requested_startup": startup,
        "startup_dataset": startup_slug,
        "supplied_contacts": supplied_contacts,
        "dealum_contact": _person_snapshot(dealum_contact) if dealum_contact else None,
        "startup_profiles": [profile.content() for profile in startup_profiles],
        "expert_ranking": expert_content,
        "selected_bcc_experts": [_person_snapshot(person) for person in bcc_people],
        "reconciled_contacts": [
            {
                "role": item.role,
                "person": _person_snapshot(item.person),
                "source": item.source,
                "reference_email": item.reference_email,
                "selected_email": item.selected_email,
                "status": item.status,
            }
            for item in founder_resolutions + investor_resolutions
        ],
        "workflow_policy": {
            "settings": settings,
            "supplied_contacts_are_authoritative": True,
            "interested_investors_with_email_remain_in_cc_even_if_opted_out": True,
            "preference_opt_outs_excluded_from_bcc": True,
            "member_email_priority": ["investor.sictic.ch", "sictic.ch", "other"],
        },
        "draft_insight": _render_review_notices(
            action_notices, informational_notices,
        ) + content,
    }
    logger.info("[%s] Reviewing deep-dive invitation for additional Ops notices", startup_slug)
    additions = await generate_json(
        config["review_prompt"] + "\n\nReview input (JSON):\n"
        + json.dumps(review_input, ensure_ascii=False),
        config["review_schema"],
        reviewer=partial(
            _review_additions,
            existing_notices=action_notices + informational_notices,
        ),
    )
    for category, notices in (
        ("additional_actions", action_notices),
        ("additional_information", informational_notices),
    ):
        notices.extend(
            f"{finding['message']} Evidence: {finding['evidence']}"
            for finding in additions[category]
        )
    insight.save(_render_review_notices(action_notices, informational_notices) + content)
    logger.info("[%s] Saved deep-dive invitation draft to %s", startup_slug, insight.path)
    return [insight]
