"""043 T113 verification record, bilingual reasons and tenant-isolation API contracts."""
from contract.test_investigation_session_api import (  # noqa: F401
    test_claim_revision_appends_evidence_reopens_question_and_is_idempotent,
    test_cross_owner_and_missing_resources_have_identical_404,
    test_headers_bilingual_errors_and_internal_secret_never_leak,
)
