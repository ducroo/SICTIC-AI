import importlib
import json
from unittest.mock import AsyncMock

import pytest

from lib.datasets.chunking import build_chunk
from lib.infrastructure.configuration import load_repository_config
from lib.people.model import Person


@pytest.fixture
def reconciliation(mock_env, monkeypatch):
    module = importlib.import_module("skills.persons_in_dataset.reconciliation")
    monkeypatch.setattr(module, "generate_json", AsyncMock(return_value={"persons": [
        {"full_name": "Jane Doe", "linkedin_id": "jane-id", "email_addresses": ["jane@example.com"]},
    ]}))
    return module


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["", "   "])
async def test_empty_people_are_dropped_but_sparse_identities_survive(reconciliation, name):
    reconciliation.generate_json.return_value = {"persons": [
        {"full_name": name, "linkedin_id": "", "email_addresses": []},
        {"full_name": "", "linkedin_id": "jane-id", "email_addresses": []},
        {"full_name": "", "linkedin_id": "", "email_addresses": ["ann@example.com"]},
        {"full_name": "John Smith", "linkedin_id": "", "email_addresses": []},
    ]}
    result = await reconciliation.reconcile_people([], [], startup_context="Acme", company_names=["acme"],
        config=load_repository_config("persons_in_dataset", "discovery"))
    assert [person.identifier for person in result] == ["jane-id", "ann@example.com", "john-smith"]
    reconciliation.generate_json.assert_awaited_once()


@pytest.mark.asyncio
async def test_one_call_uses_compact_history_and_keeps_person_evidence(reconciliation):
    chunk = build_chunk("Jane Doe founded Acme. Contact jane@example.com", "team.md", 3, 0)
    person = Person(full_name="Jane Doe", linkedin_id="jane-id", mentions=[chunk], linkedin_profile={
        "summary": "Unrelated long biography" * 5000,
        "positions": [{"title": "Founder", "company": {"name": "Acme"}, "timePeriod": {"startDate": {"year": 2020}}}],
    })
    result = await reconciliation.reconcile_people([person], [], startup_context="Acme startup", company_names=["acme"], config=load_repository_config("persons_in_dataset", "discovery"))
    reconciliation.generate_json.assert_awaited_once()
    prompt = reconciliation.generate_json.await_args.args[0]
    assert "Startup context:\nAcme startup" in prompt
    assert "Unrelated long biography" not in prompt
    assert '"year": 2020' in prompt
    assert "Page: 3" in prompt
    assert result[0].mentions == [chunk]
    assert result[0].linkedin_profile == person.linkedin_profile


@pytest.mark.asyncio
async def test_cloud_roster_keeps_all_candidates_with_a_tiny_ollama_cap(reconciliation, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "openai/test")
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH_MAX", "1")
    people = [
        Person(full_name="Jane Doe", linkedin_profile={"publicIdentifier": "jane-id"}),
        Person(full_name="John Smith"),
    ]
    await reconciliation.reconcile_people(
        people, [], startup_context="Acme", company_names=["acme"],
        config=load_repository_config("persons_in_dataset", "discovery"),
    )
    reconciliation.generate_json.assert_awaited_once()
    prompt = reconciliation.generate_json.await_args.args[0]
    assert '"publicIdentifier": "jane-id"' in prompt
    assert '"full_name": "John Smith"' in prompt


@pytest.mark.asyncio
async def test_linkedin_overflow_fails_before_any_llm_call(reconciliation, monkeypatch):
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH_MAX", "100")
    monkeypatch.setattr(reconciliation, "token_counter", lambda **kwargs: 100 if "mandatory-person" in kwargs.get("text", "") else 1)
    config = load_repository_config("persons_in_dataset", "discovery")
    people = [Person(linkedin_id="mandatory-person")]
    with pytest.raises(ValueError, match="LinkedIn candidates exceed"):
        await reconciliation.reconcile_people(people, [], startup_context="Acme", company_names=["acme"], config=config)
    reconciliation.generate_json.assert_not_awaited()


def test_one_prompt_prioritizes_linkedin_then_summed_document_weights(reconciliation, monkeypatch):
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH_MAX", "10000")
    # Exact, deterministic character-sized tokens isolate the selection contract.
    monkeypatch.setattr(reconciliation, "token_counter", lambda **kw: len(kw["text"]) if "text" in kw else len(kw["messages"][0]["content"]))
    config = load_repository_config("persons_in_dataset", "discovery")
    config["instructions"] = "Select people"
    website = build_chunk("Candidates", "website/team.md", 1, 0)
    dedicated = build_chunk("Contact", "contact.md", 1, 0)
    email = Person(email_addresses=["weighted@example.com"], mentions=[website, dedicated])
    weak = [Person(full_name=f"Candidate {i}", mentions=[website]) for i in range(100)]
    linkedin = Person(linkedin_id="mandatory-id")
    people = [*weak, email, linkedin]
    prompt, selected = reconciliation._prepare_prompt(people, [], startup_context="Acme", company_names=["acme"], config=config)
    assert selected[:2] == [linkedin, email]
    assert len(selected) < len(people)
    assert '"mandatory-id"' in prompt
    assert people[-1] is linkedin  # caller ordering is unchanged
    schema_overhead = reconciliation.schema_prompt_block(config["response_schema"]) + "\n\n"
    import json
    assert len(schema_overhead + prompt) + len(json.dumps(reconciliation.json_schema_response_format(config["response_schema"]))) <= 7500


@pytest.mark.asyncio
async def test_more_than_thirty_candidates_fit_in_one_request(reconciliation, monkeypatch):
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH_MAX", "262144")
    people = [Person(full_name=f"Candidate {i}") for i in range(100)]
    config = load_repository_config("persons_in_dataset", "discovery")
    prompt, selected = reconciliation._prepare_prompt(people, [], startup_context="Acme", company_names=["acme"], config=config)
    assert len(selected) == 100
    await reconciliation.reconcile_people(people, [], startup_context="Acme", company_names=["acme"], config=config)
    reconciliation.generate_json.assert_awaited_once()


def test_mandatory_context_overflow(reconciliation, monkeypatch):
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH_MAX", "1")
    with pytest.raises(ValueError, match="Startup/team context"):
        reconciliation._prepare_prompt([], [], startup_context="Acme", company_names=["acme"], config=load_repository_config("persons_in_dataset", "discovery"))


@pytest.mark.parametrize("name,email,noisy", [
    ("Christoph Muster", "c.muster@example.com", "Christoph Muster"),
    ("Gianina Muster-Beispiel", "g.muster@example.com", "Gianina Muster-BeispielCo-Founder"),
    ("Karim Sample", "k.sample@example.com", "Karim Sample Co-Founder"),
])
def test_complementary_fragments_enrich_one_clean_person(reconciliation, name, email, noisy):
    name_chunk = build_chunk(name, "team.md", 1, 0)
    email_chunk = build_chunk(email, "contact.md", 1, 0)
    candidates = [Person(full_name=noisy, mentions=[name_chunk]),
                  Person(email_addresses=[email], mentions=[email_chunk])]
    result = reconciliation._enrich_person(Person(full_name=name, email_addresses=[email]), candidates)
    assert result.full_name == name
    assert result.email_addresses == [email]
    assert {c.chunk_id for c in result.mentions} == {name_chunk.chunk_id, email_chunk.chunk_id}
    assert candidates[0].email_addresses == []
    assert candidates[1].full_name == ""
    result.mentions.clear()
    assert candidates[0].mentions == [name_chunk]


def test_unmatched_returned_person_is_preserved(reconciliation):
    person = Person(full_name="New Person", linkedin_id="new-id")
    result = reconciliation._enrich_person(person, [Person(full_name="Jane Doe")])
    assert result == person
    assert result is not person


def test_matching_candidate_enriches_missing_id_and_metadata(reconciliation):
    candidate = Person(full_name="Jane Doe", linkedin_id="jane-id",
                       adhoc_data={"test": {"role": "CEO"}})
    result = reconciliation._enrich_person(Person(full_name="Jane Doe"), [candidate])
    assert result.linkedin_id == "jane-id"
    assert result.adhoc_data == candidate.adhoc_data
    result.adhoc_data["test"]["role"] = "CTO"
    assert candidate.adhoc_data["test"]["role"] == "CEO"


def test_conflicting_ids_do_not_override_returned_identity(reconciliation):
    candidates = [Person(full_name="Jane Doe", linkedin_id="jane-one", email_addresses=["one@example.com"]),
                  Person(full_name="Jane Doe", linkedin_id="jane-two", email_addresses=["two@example.com"])]
    result = reconciliation._enrich_person(Person(full_name="Jane Doe", linkedin_id="returned-id"), candidates)
    assert result.linkedin_id == "returned-id"
    assert result.email_addresses == []


def test_multiple_candidate_ids_are_not_arbitrarily_assigned(reconciliation):
    candidates = [Person(full_name="Jane Doe", linkedin_id="jane-one", email_addresses=["one@example.com"]),
                  Person(full_name="Jane Doe", linkedin_id="jane-two", email_addresses=["two@example.com"]),
                  Person(full_name="Jane Doe", email_addresses=["supported@example.com"])]
    result = reconciliation._enrich_person(Person(full_name="Jane Doe"), candidates)
    assert result.linkedin_id == ""
    assert result.email_addresses == ["supported@example.com"]


def test_exact_id_also_collects_idless_fragments(reconciliation):
    chunk = build_chunk("jane@example.com", "contact.md", 1, 0)
    candidates = [Person(full_name="Jane Doe", linkedin_id="jane-one"),
                  Person(full_name="Jane Doe", linkedin_id="jane-two", email_addresses=["other@example.com"]),
                  Person(email_addresses=["jane@example.com"], mentions=[chunk])]
    result = reconciliation._enrich_person(Person(full_name="Jane Doe", linkedin_id="jane-one",
                                                  email_addresses=["jane@example.com"]), candidates)
    assert result.linkedin_id == "jane-one"
    assert result.email_addresses == ["jane@example.com"]
    assert result.mentions == [chunk]


@pytest.mark.asyncio
async def test_returned_people_are_the_only_roster_members(reconciliation):
    chunk = build_chunk("Christoph Muster: c.muster@example.com", "team.md", 1, 0)
    candidates = [Person(full_name="Christoph Muster", mentions=[chunk]),
                  Person(email_addresses=["c.muster@example.com"]), Person(full_name="Unselected Person")]
    response = {"persons": [
        {"full_name": "Christoph Muster", "linkedin_id": "", "email_addresses": ["c.muster@example.com"]},
    ]}
    reconciliation.generate_json.return_value = response
    result = await reconciliation.reconcile_people(candidates, [], startup_context="SampleCo", company_names=["sampleco"],
        config=load_repository_config("persons_in_dataset", "discovery"))
    assert len(result) == 1
    assert result[0].full_name == "Christoph Muster"
    assert result[0].email_addresses == ["c.muster@example.com"]
    assert result[0].mentions == [chunk]


def test_response_schema_objects_are_closed_and_require_all_fields():
    schema = load_repository_config("persons_in_dataset", "discovery")["response_schema"]
    assert set(schema["properties"]) == {"persons"}

    def check(value):
        if isinstance(value, dict):
            if "properties" in value:
                assert value.get("additionalProperties") is False
                assert set(value.get("required", [])) == set(value["properties"])
            for child in value.values():
                check(child)
        elif isinstance(value, list):
            for child in value:
                check(child)
    check(schema)


@pytest.mark.asyncio
async def test_returned_person_without_candidate_match_is_preserved(reconciliation):
    chunk = build_chunk("Jane Doe founded Acme. jane@example.com https://linkedin.com/in/jane-id/", "team.md", 1, 0)
    reconciliation.generate_json.return_value = {"persons": [
        {"full_name": "Additional Name", "linkedin_id": "additional-id", "email_addresses": ["ADDITIONAL@example.com"]},
    ]}
    result = await reconciliation.reconcile_people([], [chunk], startup_context="Acme", company_names=["acme"], config=load_repository_config("persons_in_dataset", "discovery"))
    assert result[0].full_name == "Additional Name"
    assert result[0].linkedin_id == "additional-id"
    assert result[0].email_addresses == ["additional@example.com"]
    reviewer = reconciliation.generate_json.await_args.kwargs["reviewer"]
    assert reviewer(reconciliation.generate_json.return_value).accepted


def test_roster_review_rejects_repeated_identity_in_persons(reconciliation):
    first = {"full_name": "Jane Doe", "linkedin_id": "jane-id", "email_addresses": []}
    second = {**first, "email_addresses": ["jane@example.com"]}
    review = reconciliation._review_roster(
        {"persons": [
            first,
            second,
        ]}, verified_ids=set(),
    )
    assert not review.accepted
    assert "row 2 repeats an earlier identity" in review.problems[0]


@pytest.mark.asyncio
async def test_roster_generation_retries_same_name_with_unverified_id(reconciliation, monkeypatch):
    generation = importlib.import_module("lib.infrastructure.ai_text_generation.generation")
    current = {"full_name": "Jane Doe", "linkedin_id": "jane-current", "email_addresses": []}
    outdated = {"full_name": "Jane Doe", "linkedin_id": "jane-old", "email_addresses": ["jane@example.com"]}
    corrected = {**current, "email_addresses": outdated["email_addresses"]}
    request = AsyncMock(side_effect=[
        json.dumps({"persons": [
            current,
            outdated,
        ]}),
        json.dumps({"reasoning": "The documents identify one person.", "persons": [corrected]}),
    ])
    monkeypatch.setattr(generation, "_request_text_waiting_out_rate_limits", request)
    monkeypatch.setattr(reconciliation, "generate_json", generation.generate_json)
    people = await reconciliation.reconcile_people(
        [Person(**current, linkedin_profile={"fullName": "Jane Doe"}), Person(**outdated)],
        [], startup_context="Acme", company_names=["acme"],
        config=load_repository_config("persons_in_dataset", "discovery"),
    )

    assert request.await_count == 2
    retry_prompt = request.await_args.kwargs["prompt"]
    assert "jane-current (verified profile)" in retry_prompt
    assert "jane-old (unverified ID)" in retry_prompt
    assert [(p.linkedin_id, p.email_addresses) for p in people] == [("jane-current", ["jane@example.com"])]


@pytest.mark.parametrize("verified_ids, second_emails", [
    ({"jane-one", "jane-two"}, []),
    ({"jane-one"}, ["jane.two@example.com"]),
])
def test_roster_review_accepts_distinct_people_with_the_same_name(reconciliation, verified_ids, second_emails):
    result = {"persons": [
        {"full_name": "Jane Doe", "linkedin_id": "jane-one", "email_addresses": ["jane.one@example.com"]},
        {"full_name": "Jane Doe", "linkedin_id": "jane-two", "email_addresses": second_emails},
    ]}
    assert reconciliation._review_roster(result, verified_ids=verified_ids).accepted


@pytest.mark.asyncio
async def test_person_list_merges_duplicate_ids_but_preserves_distinct_ids(reconciliation):
    reconciliation.generate_json.return_value["persons"] += [
        {"full_name": "Jane Doe", "linkedin_id": "jane-id", "email_addresses": []},
        {"full_name": "Jane Doe", "linkedin_id": "other-id", "email_addresses": []}]
    result = await reconciliation.reconcile_people([Person(full_name="Jane Doe", linkedin_id="jane-id")], [], startup_context="Acme", company_names=["acme"], config=load_repository_config("persons_in_dataset", "discovery"))
    assert [p.linkedin_id for p in result] == ["jane-id", "other-id"]


@pytest.mark.asyncio
async def test_cached_profile_coverage_restores_missing_context_without_including_unselected_people(reconciliation):
    from copy import deepcopy
    existing = Person(full_name="Jane Doe", linkedin_id="jane-id", linkedin_profile={"publicIdentifier": "jane-id", "headline": "Founder at Acme"})
    missing = Person(full_name="Alex Other", linkedin_id="alex-other", linkedin_profile={"publicIdentifier": "alex-other", "headline": "Employee at Other AG"})
    candidates = [existing]
    cached = [deepcopy(existing), missing, deepcopy(missing)]
    original = deepcopy((candidates, cached))
    result = await reconciliation.reconcile_people(candidates, [], startup_context="Acme", company_names=["acme"],
        config=load_repository_config("persons_in_dataset", "discovery"), cached_profiles=cached)
    prompt = reconciliation.generate_json.await_args.args[0]
    records = [json.loads(row) for row in prompt.split("Candidate evidence records:\n", 1)[1].splitlines()]
    assert [record["publicIdentifier"] for record in records].count("jane-id") == 1
    assert [record["publicIdentifier"] for record in records].count("alex-other") == 1
    assert next(record for record in records if record["publicIdentifier"] == "alex-other")["headline"] == "Employee at Other AG"
    assert [person.linkedin_id for person in result] == ["jane-id"]
    assert (candidates, cached) == original


@pytest.mark.asyncio
async def test_same_id_without_profile_does_not_satisfy_profile_coverage(reconciliation):
    person = Person(full_name="Jane Doe", linkedin_id="jane-id")
    profile = Person(full_name="Jane Doe", linkedin_id="jane-id", linkedin_profile={"publicIdentifier": "jane-id", "headline": "Founder at Acme"})
    result = await reconciliation.reconcile_people([person], [], startup_context="Acme", company_names=["acme"],
        config=load_repository_config("persons_in_dataset", "discovery"), cached_profiles=[profile])
    prompt = reconciliation.generate_json.await_args.args[0]
    records = [json.loads(row) for row in prompt.split("Candidate evidence records:\n", 1)[1].splitlines()]
    assert sum(record.get("publicIdentifier") == "jane-id" for record in records) == 1
    assert result[0].linkedin_profile == profile.linkedin_profile
    assert person.linkedin_profile == {}


@pytest.mark.asyncio
async def test_missing_profile_is_checked_by_payload_identity_not_person_name(reconciliation):
    candidates = [Person(full_name="Jane Doe", linkedin_id="jane-old")]
    profile = Person(full_name="Jane Doe", linkedin_id="jane-current", linkedin_profile={"publicIdentifier": "jane-current"})
    await reconciliation.reconcile_people(candidates, [], startup_context="Acme", company_names=["acme"],
        config=load_repository_config("persons_in_dataset", "discovery"), cached_profiles=[profile])
    prompt = reconciliation.generate_json.await_args.args[0]
    assert '"publicIdentifier": "jane-current"' in prompt
    assert '"linkedin_id": "jane-old"' in prompt
    assert candidates[0].linkedin_id == "jane-old"


@pytest.mark.asyncio
async def test_serialized_context_must_contain_each_profile_identity(reconciliation, monkeypatch):
    person = Person(full_name="Jane Doe", linkedin_id="jane-id", linkedin_profile={"publicIdentifier": "jane-id"})
    original = reconciliation.condense_profile

    def drop_profile_identity(*args, **kwargs):
        result = original(*args, **kwargs)
        result.pop("publicIdentifier")
        return result

    monkeypatch.setattr(reconciliation, "condense_profile", drop_profile_identity)
    with pytest.raises(ValueError, match="LinkedIn profiles missing.*jane-id"):
        await reconciliation.reconcile_people([person], [], startup_context="Acme", company_names=["acme"],
            config=load_repository_config("persons_in_dataset", "discovery"))
    reconciliation.generate_json.assert_not_awaited()


@pytest.mark.asyncio
async def test_restored_profile_cannot_be_silently_dropped_at_context_limit(reconciliation, monkeypatch):
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH_MAX", "100")
    monkeypatch.setattr(reconciliation, "token_counter", lambda **kw: 100 if '"publicIdentifier": "mandatory-profile"' in kw.get("text", "") else 1)
    profile = Person(full_name="Profile Owner", linkedin_profile={"publicIdentifier": "mandatory-profile"})
    with pytest.raises(ValueError, match="LinkedIn candidates exceed"):
        await reconciliation.reconcile_people([], [], startup_context="Acme", company_names=["acme"],
            config=load_repository_config("persons_in_dataset", "discovery"), cached_profiles=[profile])
    reconciliation.generate_json.assert_not_awaited()


@pytest.mark.asyncio
async def test_empty_persons_list_does_not_restore_cached_people_to_output(reconciliation):
    reconciliation.generate_json.return_value = {"persons": []}
    profile = Person(full_name="Jane Doe", linkedin_id="jane-id", linkedin_profile={"publicIdentifier": "jane-id"})
    result = await reconciliation.reconcile_people([], [], startup_context="Acme", company_names=["acme"],
        config=load_repository_config("persons_in_dataset", "discovery"), cached_profiles=[profile])
    assert result == []
    assert '"publicIdentifier": "jane-id"' in reconciliation.generate_json.await_args.args[0]


@pytest.mark.asyncio
async def test_generation_corrects_obsolete_two_list_response(reconciliation, monkeypatch):
    generation = importlib.import_module("lib.infrastructure.ai_text_generation.generation")
    row = {"full_name": "Jane Doe", "linkedin_id": "jane-id", "email_addresses": []}
    request = AsyncMock(side_effect=[
        json.dumps({"existing_persons": [row], "additional_persons": []}),
        json.dumps({"reasoning": "Use the required persons field.", "persons": [row]}),
    ])
    monkeypatch.setattr(generation, "_request_text_waiting_out_rate_limits", request)
    monkeypatch.setattr(reconciliation, "generate_json", generation.generate_json)
    people = await reconciliation.reconcile_people([], [], startup_context="Acme", company_names=["acme"],
        config=load_repository_config("persons_in_dataset", "discovery"))
    assert request.await_count == 2
    assert [(p.full_name, p.linkedin_id) for p in people] == [("Jane Doe", "jane-id")]


@pytest.mark.asyncio
async def test_verified_aliases_resolve_before_enrichment_and_merge(reconciliation, monkeypatch):
    from lib.people.linkedin.journal import resolve_linkedin_id

    new = {"full_name": "Jane Doe", "linkedin_id": "jane-current", "email_addresses": []}
    old = {**new, "linkedin_id": "jane-old", "email_addresses": ["jane@example.com"]}
    distinct = {**new, "linkedin_id": "jane-other"}
    profile = {"publicIdentifier": "jane-current"}
    result = {"persons": [old, new, distinct]}

    async def generate(_prompt, _schema, *, reviewer):
        assert reviewer(result).accepted
        return result

    monkeypatch.setattr(reconciliation, "generate_json", generate)
    people = await reconciliation.reconcile_people(
        [Person(**new, linkedin_profile=profile),
         Person(**distinct, linkedin_profile={"publicIdentifier": "jane-other"})],
        [], startup_context="Acme", company_names=["acme"],
        config=load_repository_config("persons_in_dataset", "discovery"),
        resolve_linkedin_id=lambda identity: resolve_linkedin_id(identity, {"jane-old": ["jane-current"]}),
    )

    assert [(person.linkedin_id, person.email_addresses) for person in people] == [
        ("jane-current", ["jane@example.com"]), ("jane-other", []),
    ]
    assert people[0].linkedin_profile == profile
