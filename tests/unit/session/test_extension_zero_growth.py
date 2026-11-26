"""043 T144 consecutive Knowledge Pack and Provider registrations cause zero kernel growth."""
from unit.session.test_extension_catalog import (  # noqa: F401
    test_knowledge_and_two_provider_types_share_one_projection_without_kernel_growth,
)
from unit.session.test_knowledge_pack import (  # noqa: F401
    test_consecutive_pack_registration_leaves_loop_and_planner_fingerprints_unchanged,
)
from unit.session.test_capability_registry import *  # noqa: F401,F403
