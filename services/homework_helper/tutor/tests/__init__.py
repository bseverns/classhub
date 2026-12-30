from .test_access import (
    HelperAdminAccessTests,
    HelperCSPModeTests,
    HelperSecurityHeaderTests,
    HelperSiteModeTests,
)
from .test_chat_endpoint import HelperChatAuthTests
from .test_engine import (
    AuthEngineTests,
    BackendEngineTests,
    HeuristicsEngineTests,
    RuntimeEngineTests,
)
from .test_events import ClassHubEventForwardingTests
from .test_internal_rag_status import HelperInternalRagStatusTests
from .test_internal_reset import HelperInternalResetTests
from .test_view_modules import (
    HelperChatRequestModuleTests,
    HelperChatRuntimeModuleTests,
)

__all__ = [
    "AuthEngineTests",
    "BackendEngineTests",
    "ClassHubEventForwardingTests",
    "HeuristicsEngineTests",
    "HelperAdminAccessTests",
    "HelperChatAuthTests",
    "HelperCSPModeTests",
    "HelperInternalResetTests",
    "HelperInternalRagStatusTests",
    "HelperChatRequestModuleTests",
    "HelperChatRuntimeModuleTests",
    "HelperSecurityHeaderTests",
    "HelperSiteModeTests",
    "RuntimeEngineTests",
]


def load_tests(loader, tests, pattern):
    # The aliases above support targeted labels, not an exhaustive test list.
    return loader.discover(__name__, pattern=pattern or "test*.py")
