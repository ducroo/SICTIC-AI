ADMIN_ONLY_HARNESS_COMMANDS = {
    "/config",
    "/sync",
    "/dealum_import",
    "/import_companyresearch",
}

# These commands exercise dispatch with their workflow-specific fixtures.
FOCUSED_HARNESS_TESTS = {
    "/recruiting": "tests/skills/test_recruiting.py",
    "/dataroom_review": "tests/skills/test_dataroom_review.py",
}

SKILL_COVERAGE = {
    "advocates": "local-smoke",
    "application_feedback": "existing-unit",
    "bulk_refresh": "existing-unit",
    "captable_analysis": "harness-smoke",
    "captable": "harness-smoke",
    "captable_build": "harness-smoke",
    "cla_review": "local-smoke",
    "comparison_benchmarks": "docs-only",
    "submission_ready": "local-smoke",
    "dataset_chat": "harness-smoke",
    "dataset_maintenance": "existing-unit",
    "dossier_maintenance": "utility-smoke",
    "deep_dive_invitation": "local-smoke",
    "dd_checks": "local-smoke",
    "dd_priorities": "local-smoke",
    "dealum_import": "utility-smoke",
    "import_companyresearch": "existing-unit",
    "expert_search": "local-smoke",
    "harness": "existing-unit",
    "investor_profile": "local-smoke",
    "linkedin_maintenance": "utility-smoke",
    "llm_chat": "utility-smoke",
    "member_preferences": "utility-smoke",
    "person_profile": "local-smoke",
    "pitch_deck_review": "harness-smoke",
    "dataroom_review": "existing-unit",
    "persons_in_dataset": "existing-unit",
    "potential_investors": "local-smoke",
    "ranking": "utility-smoke",
    "recruiting": "existing-unit",
    "sha_review": "local-smoke",
    "send_gmail": "utility-smoke",
    "standards_and_architecture": "docs-only",
    "startup_profile": "local-smoke",
    "startup_sector": "existing-unit",
    "startup_traction": "local-smoke",
    "startup_website_import": "utility-smoke",
    "suggested_startups": "local-smoke",
    "team_profile": "local-smoke",
    "team_profile_revised": "local-smoke",
}

SKILL_COVERAGE_REASONS = {
    "docs-only": "Instruction-only skill package; import and SKILL.md contracts are the behavioral surface.",
    "existing-unit": "Covered by existing focused tests outside the skill harness suite.",
    "harness-smoke": "Covered through the slash-command harness with mocked service boundaries.",
    "local-smoke": "Runs against local temp datasets with external services mocked.",
    "utility-smoke": "Covered by deterministic local unit/smoke tests for cheap public behavior.",
}

HARNESS_SMOKE_COMMANDS = {
    "/dataset_chat": "/dataset_chat example-startup What is the fixture?",
    "/startup_profile": "/startup_profile example-startup",
    "/startup_sector": "/startup_sector example-startup",
    "/startup_traction": "/startup_traction example-startup",
    "/persons_in_dataset": "/persons_in_dataset sictic-members",
    "/person_profile": "/person_profile sictic-members --include all",
    "/team_profile": "/team_profile example-startup",
    "/team_profile_revised": "/team_profile_revised example-startup",
    "/investor_profile": "/investor_profile --dossier sictic-members",
    "/expert_search": "/expert_search example-startup",
    "/potential_investors": "/potential_investors example-startup",
    "/member_preferences": "/member_preferences",
    "/deep_dive_invitation": (
        "/deep_dive_invitation --startup example-startup "
        "--founders Jane <jane@example.com>"
    ),
    "/advocates": '/advocates fixture-event --description "Fixture event"',
    "/suggested_startups": (
        "/suggested_startups --startups example-startup "
        '--include "Jane Doe" --top-k 1'
    ),
    "/dd_checks": "/dd_checks example-startup",
    "/dd_priorities": "/dd_priorities example-startup",
    "/submission_ready": "/submission_ready example-startup",
    "/pitch_deck_review": "/pitch_deck_review example-startup",
    "/sha_review": "/sha_review example-startup",
    "/captable_build": "/captable_build example-startup",
    "/captable": "/captable example-startup",
    "/captable_analysis": "/captable_analysis example-startup",
    "/cla_review": "/cla_review example-startup",
}
