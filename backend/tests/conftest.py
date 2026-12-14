import pytest

from backend.auth import current_handler, senior_handler
from backend.main import app


@pytest.fixture(autouse=True)
def signed_in_as_dana():
    handler = {
        "handler_id": "HND-01",
        "name": "Dana Whitfield",
        "role": "Senior Claims Handler",
        "email": "dana.whitfield@undercover.example",
        "can_approve_over_limit": True,
    }
    app.dependency_overrides[current_handler] = lambda: handler
    app.dependency_overrides[senior_handler] = lambda: handler
    yield handler
    app.dependency_overrides.clear()
