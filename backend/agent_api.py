"""The claim agent's own API document, made from the app's routes."""

from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from fastapi.routing import APIRoute

OPERATIONS = {
    "get_claim",
    "get_policy",
    "get_claim_history",
    "search_documents",
    "read_section",
    "calculate_payout",
    "record_decision",
    "pay_claim",
}


def document(app: FastAPI) -> dict[str, Any]:
    """Return the OpenAPI document with only the claim agent's operations."""
    routes = [
        route
        for route in app.routes
        if isinstance(route, APIRoute) and route.operation_id in OPERATIONS
    ]
    document = get_openapi(
        title=f"{app.title} claim agent",
        version=app.version,
        routes=routes,
    )
    document.pop("servers", None)
    components = document.get("components") or {}
    components.pop("securitySchemes", None)
    for operations in document.get("paths", {}).values():
        for operation in operations.values():
            operation.pop("security", None)
    return document
