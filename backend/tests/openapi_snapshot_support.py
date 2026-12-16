"""Shared, side-effect-free OpenAPI generation and snapshot contract checks."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

from fastapi import FastAPI
from pydantic import SecretStr

from app.api.deps import get_app_settings
from app.config import Settings
from app.services.health_service import DependencyHealth
from tests.app_support import build_test_app

BACKEND_DIRECTORY = Path(__file__).resolve().parents[1]
SNAPSHOT_PATH = BACKEND_DIRECTORY / "tests" / "snapshots" / "openapi.json"

EXPECTED_OPERATIONS = frozenset(
    {
        ("get", "/health"),
        ("post", "/auth/login"),
        ("post", "/auth/logout"),
        ("get", "/auth/me"),
        ("get", "/orders"),
        ("get", "/orders/{order_id}"),
        ("get", "/tickets"),
        ("post", "/tickets"),
        ("get", "/tickets/{ticket_id}"),
        ("get", "/tickets/{ticket_id}/evidence"),
        ("get", "/tickets/{ticket_id}/messages"),
        ("post", "/tickets/{ticket_id}/messages"),
        ("post", "/tickets/{ticket_id}/evidence"),
        ("get", "/tickets/{ticket_id}/evidence/{evidence_id}"),
        ("get", "/runs/{run_id}"),
        ("get", "/runs/{run_id}/events"),
        ("get", "/approvals"),
        ("get", "/approvals/{approval_id}"),
        ("get", "/policies"),
        ("get", "/policies/{document_key}/{version}"),
        ("get", "/reviewer/tickets"),
        ("get", "/tickets/{ticket_id}/review"),
        ("post", "/approvals/{approval_id}/decision"),
        ("post", "/tickets/{ticket_id}/notes"),
    }
)
HTTP_METHODS = frozenset(
    {"get", "post", "put", "patch", "delete", "options", "head", "trace"}
)
FORBIDDEN_METHODS = frozenset({"put", "patch", "delete"})
FORBIDDEN_REQUEST_PROPERTIES = frozenset(
    {"customer_id", "role", "status", "reviewer_id", "sender_role", "card_type"}
)

_WINDOWS_ABSOLUTE_PATH = re.compile(r"(?i)\b[A-Z]:\\")
_COMMON_ABSOLUTE_PATH = re.compile(r"(?:^|[\s\"'])/(?:Users|home|tmp|var|mnt)/")
_HOSTNAME = re.compile(
    r"(?i)(?:\blocalhost\b|\b127\.0\.0\.1\b|\b[a-z0-9-]+\.(?:com|net|org|io|dev|test|local)\b)"
)
_URL = re.compile(r"(?i)\b(?:https?|wss?)://")
_CREDENTIAL_URL = re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^@\s/]+@")
_JWT = re.compile(r"\beyJ[a-zA-Z0-9_-]{8,}\.[a-zA-Z0-9_-]+\.[a-zA-Z0-9_-]+\b")
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(?:api[_-]?key|secret|jwt[_-]?secret|access[_-]?token)\s*[:=]\s*[^\s,;}]+"
)
_BEARER_TOKEN = re.compile(r"(?i)\bBearer\s+[a-z0-9._~-]{12,}")


def _synthetic_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr("postgresql+psycopg://openapi:fake@127.0.0.1:5432/app_test"),
        test_database_url=SecretStr(
            "postgresql+psycopg://openapi:fake@127.0.0.1:5432/openapi_test"
        ),
        jwt_secret=SecretStr("synthetic-p1-16-openapi-secret-" + "s" * 48),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-openapi-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
    )


async def _synthetic_health() -> DependencyHealth:
    return DependencyHealth(database="ok", mock_service="ok")


def build_openapi_schema() -> dict[str, Any]:
    """Build OpenAPI from a new factory app with synthetic, nonconnecting settings."""
    app: FastAPI = build_test_app(health_checker=_synthetic_health)
    settings = _synthetic_settings()
    app.dependency_overrides[get_app_settings] = lambda: settings
    return app.openapi()


def load_snapshot() -> dict[str, Any]:
    with SNAPSHOT_PATH.open("r", encoding="utf-8") as snapshot_file:
        return cast(dict[str, Any], json.load(snapshot_file))


def operation_pairs(schema: Mapping[str, Any]) -> frozenset[tuple[str, str]]:
    paths = schema.get("paths", {})
    return frozenset(
        (method.casefold(), path)
        for path, path_item in paths.items()
        for method in path_item
        if method.casefold() in HTTP_METHODS
    )


def _format_pairs(pairs: Iterable[tuple[str, str]]) -> str:
    if not pairs:
        return "  (none)"
    return "\n".join(f"  {method.upper()} {path}" for method, path in sorted(pairs))


def assert_exact_operations(schema: Mapping[str, Any]) -> None:
    actual = set(operation_pairs(schema))
    expected = set(EXPECTED_OPERATIONS)
    if actual == expected:
        return
    raise AssertionError(
        "OpenAPI operation set differs from the approved endpoints.\n"
        f"Added:\n{_format_pairs(actual - expected)}\n"
        f"Missing:\n{_format_pairs(expected - actual)}"
    )


def assert_no_forbidden_methods(schema: Mapping[str, Any]) -> None:
    forbidden = {
        (method.casefold(), path)
        for path, path_item in schema.get("paths", {}).items()
        for method in path_item
        if method.casefold() in FORBIDDEN_METHODS
    }
    if forbidden:
        raise AssertionError(
            "OpenAPI contains forbidden mutation methods:\n" + _format_pairs(forbidden)
        )


def assert_no_internal_paths(schema: Mapping[str, Any]) -> None:
    paths = schema.get("paths", {})
    forbidden = sorted(
        path for path in paths if "admin" in path.casefold() or "_test" in path.casefold()
    )
    if forbidden:
        raise AssertionError("OpenAPI contains internal paths: " + ", ".join(forbidden))


def assert_evidence_upload_is_multipart(schema: Mapping[str, Any]) -> None:
    operation = schema.get("paths", {}).get("/tickets/{ticket_id}/evidence", {}).get("post")
    if operation is None:
        raise AssertionError("Evidence upload operation is missing.")
    request_body = operation.get("requestBody", {})
    multipart = request_body.get("content", {}).get("multipart/form-data", {})
    body_schema = multipart.get("schema", {})
    properties = body_schema.get("properties", {})
    if (
        request_body.get("required") is not True
        or body_schema.get("type") != "object"
        or "file" not in body_schema.get("required", [])
        or properties.get("file", {}).get("format") != "binary"
    ):
        raise AssertionError("Evidence upload must document a required multipart file part.")


def _resolve_local_ref(schema: Mapping[str, Any], reference: str) -> Any:
    if not reference.startswith("#/"):
        raise AssertionError("OpenAPI request schema contains a non-local reference.")
    target: Any = schema
    for component in reference[2:].split("/"):
        component = component.replace("~1", "/").replace("~0", "~")
        if not isinstance(target, Mapping) or component not in target:
            raise AssertionError(f"OpenAPI request schema has an unresolved reference: {reference}")
        target = target[component]
    return target


def _walk_schema(
    schema: Mapping[str, Any],
    document: Mapping[str, Any],
    location: str,
    visited: frozenset[str] = frozenset(),
) -> Iterator[tuple[str, str]]:
    reference = schema.get("$ref")
    if isinstance(reference, str) and reference not in visited:
        resolved = _resolve_local_ref(document, reference)
        if isinstance(resolved, Mapping):
            yield from _walk_schema(
                resolved, document, f"{location} -> {reference}", visited | {reference}
            )

    properties = schema.get("properties", {})
    if isinstance(properties, Mapping):
        for property_name, child_schema in properties.items():
            child_location = f"{location}.{property_name}"
            if property_name in FORBIDDEN_REQUEST_PROPERTIES:
                yield property_name, child_location
            if isinstance(child_schema, Mapping):
                yield from _walk_schema(child_schema, document, child_location, visited)

    for key in ("items", "additionalProperties", "not"):
        child_schema = schema.get(key)
        if isinstance(child_schema, Mapping):
            yield from _walk_schema(child_schema, document, f"{location}.{key}", visited)

    for key in ("allOf", "anyOf", "oneOf", "prefixItems"):
        alternatives = schema.get(key, [])
        if isinstance(alternatives, list):
            for index, child_schema in enumerate(alternatives):
                if isinstance(child_schema, Mapping):
                    yield from _walk_schema(
                        child_schema, document, f"{location}.{key}[{index}]", visited
                    )


def find_forbidden_request_fields(schema: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
    found: list[tuple[str, str]] = []
    for path, path_item in schema.get("paths", {}).items():
        for method, operation in path_item.items():
            if method.casefold() not in HTTP_METHODS or not isinstance(operation, Mapping):
                continue
            request_body = operation.get("requestBody", {})
            if not isinstance(request_body, Mapping):
                continue
            body_reference = request_body.get("$ref")
            if isinstance(body_reference, str):
                request_body = _resolve_local_ref(schema, body_reference)
            if not isinstance(request_body, Mapping):
                continue
            content = request_body.get("content", {})
            if not isinstance(content, Mapping):
                continue
            for media_type, media in content.items():
                if not isinstance(media, Mapping):
                    continue
                body_schema = media.get("schema", {})
                if isinstance(body_schema, Mapping):
                    found.extend(
                        _walk_schema(
                            body_schema,
                            schema,
                            f"{method.upper()} {path} requestBody {media_type}",
                        )
                    )
    return tuple(found)


def assert_no_forbidden_request_fields(schema: Mapping[str, Any]) -> None:
    found = find_forbidden_request_fields(schema)
    if found:
        details = "\n".join(f"  {name}: {location}" for name, location in found)
        raise AssertionError("Forbidden request-body fields found:\n" + details)


def _string_values(value: Any, location: str = "root") -> Iterator[tuple[str, str]]:
    if isinstance(value, Mapping):
        for key, child in value.items():
            yield from _string_values(child, f"{location}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _string_values(child, f"{location}[{index}]")
    elif isinstance(value, str):
        yield value, location


def find_nonportable_values(schema: Mapping[str, Any]) -> tuple[str, ...]:
    issues: list[str] = []
    if schema.get("servers"):
        issues.append("root.servers contains host configuration")
    for value, location in _string_values(schema):
        if _WINDOWS_ABSOLUTE_PATH.search(value) or _COMMON_ABSOLUTE_PATH.search(value):
            issues.append(f"absolute path at {location}")
        if _URL.search(value) or _HOSTNAME.search(value):
            issues.append(f"host or URL at {location}")
        if (
            _CREDENTIAL_URL.search(value)
            or _JWT.search(value)
            or _SECRET_ASSIGNMENT.search(value)
            or _BEARER_TOKEN.search(value)
        ):
            issues.append(f"secret-like value at {location}")
    return tuple(issues)


def assert_snapshot_is_portable(schema: Mapping[str, Any]) -> None:
    issues = find_nonportable_values(schema)
    if issues:
        details = "\n  ".join(issues)
        raise AssertionError("OpenAPI snapshot contains nonportable data:\n  " + details)


def assert_error_response_contract(schema: Mapping[str, Any]) -> None:
    """Confirm documented error responses use the runtime structured error model."""
    components = schema.get("components", {}).get("schemas", {})
    if not isinstance(components, Mapping) or "ErrorResponse" not in components:
        raise AssertionError("OpenAPI has no ErrorResponse component.")
    for path, path_item in schema.get("paths", {}).items():
        for method, operation in path_item.items():
            if method.casefold() not in HTTP_METHODS or not isinstance(operation, Mapping):
                continue
            for code, response in operation.get("responses", {}).items():
                if str(code) not in {"400", "401", "403", "404", "409", "422", "500", "503"}:
                    continue
                content = response.get("content", {})
                body = content.get("application/json", {}).get("schema", {})
                if path == "/health" and str(code) == "503":
                    if body.get("$ref") != "#/components/schemas/HealthResponse":
                        raise AssertionError("GET /health response 503 must use HealthResponse.")
                    continue
                if body.get("$ref") != "#/components/schemas/ErrorResponse":
                    raise AssertionError(
                        f"{method.upper()} {path} response {code} does not use ErrorResponse."
                    )


def assert_snapshot_contracts(schema: Mapping[str, Any]) -> None:
    assert_exact_operations(schema)
    assert_no_forbidden_methods(schema)
    assert_no_internal_paths(schema)
    assert_evidence_upload_is_multipart(schema)
    assert_no_forbidden_request_fields(schema)
    assert_snapshot_is_portable(schema)
    assert_error_response_contract(schema)


def _operation_diff(
    live: Mapping[str, Any], saved: Mapping[str, Any]
) -> tuple[set[tuple[str, str]], ...]:
    live_paths = live.get("paths", {})
    saved_paths = saved.get("paths", {})
    live_pairs = set(operation_pairs(live))
    saved_pairs = set(operation_pairs(saved))
    changed = {
        pair
        for pair in live_pairs & saved_pairs
        if live_paths[pair[1]][pair[0]] != saved_paths[pair[1]][pair[0]]
    }
    return live_pairs - saved_pairs, saved_pairs - live_pairs, changed


def assert_snapshot_matches(live: Mapping[str, Any], saved: Mapping[str, Any]) -> None:
    if live == saved:
        return

    added, removed, changed = _operation_diff(live, saved)
    changed_sections = sorted(
        key
        for key in set(live) | set(saved)
        if key != "paths" and live.get(key) != saved.get(key)
    )
    message = (
        "OpenAPI snapshot differs from the generated schema.\n"
        f"Added operations:\n{_format_pairs(added)}\n"
        f"Removed operations:\n{_format_pairs(removed)}\n"
        f"Changed operations:\n{_format_pairs(changed)}\n"
        f"Changed schema sections/components: {', '.join(changed_sections) or '(none)'}\n"
        "After reviewing an intentional API change, regenerate from backend with "
        "`..\\.venv\\Scripts\\python.exe -m scripts.update_openapi_snapshot`.\n"
        "FastAPI or Pydantic dependency upgrades can also legitimately change the schema."
    )
    raise AssertionError(message)


def mutated_copy(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Make a mutable test copy without changing the committed snapshot or live schema."""
    return deepcopy(dict(schema))
