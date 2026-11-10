"""The committed OpenAPI file is the reviewed API contract."""

from copy import deepcopy
from typing import Any

import pytest

from tests.openapi_snapshot_support import (
    EXPECTED_OPERATIONS,
    assert_evidence_upload_is_multipart,
    assert_exact_operations,
    assert_no_forbidden_methods,
    assert_no_forbidden_request_fields,
    assert_no_internal_paths,
    assert_snapshot_contracts,
    assert_snapshot_is_portable,
    assert_snapshot_matches,
    build_openapi_schema,
    load_snapshot,
)


@pytest.fixture(scope="module")
def live_schema() -> dict[str, Any]:
    return build_openapi_schema()


def test_generated_schema_matches_committed_snapshot(live_schema: dict[str, Any]) -> None:
    assert_snapshot_contracts(live_schema)
    assert_snapshot_matches(live_schema, load_snapshot())


def test_schema_has_exact_implemented_method_and_path_pairs(live_schema: dict[str, Any]) -> None:
    assert len(EXPECTED_OPERATIONS) == 14
    assert_exact_operations(live_schema)


@pytest.mark.parametrize("method", ["put", "patch", "delete"])
def test_forbidden_method_check_catches_mutation(
    live_schema: dict[str, Any], method: str
) -> None:
    changed = deepcopy(live_schema)
    changed["paths"]["/forbidden"] = {method: {"responses": {"204": {"description": ""}}}}
    with pytest.raises(AssertionError, match="forbidden mutation methods"):
        assert_no_forbidden_methods(changed)


@pytest.mark.parametrize("path", ["/admin/reset", "/_test/guard"])
def test_internal_path_check_catches_hidden_routes(
    live_schema: dict[str, Any], path: str
) -> None:
    changed = deepcopy(live_schema)
    changed["paths"][path] = {"get": {"responses": {"200": {"description": ""}}}}
    with pytest.raises(AssertionError, match="internal paths"):
        assert_no_internal_paths(changed)


def test_exact_operation_check_catches_added_operation(live_schema: dict[str, Any]) -> None:
    changed = deepcopy(live_schema)
    changed["paths"]["/extra"] = {"get": {"responses": {"200": {"description": ""}}}}
    with pytest.raises(AssertionError, match="operation set differs"):
        assert_exact_operations(changed)


def test_evidence_request_body_must_be_multipart_with_a_file(
    live_schema: dict[str, Any]
) -> None:
    changed = deepcopy(live_schema)
    del changed["paths"]["/tickets/{ticket_id}/evidence"]["post"]["requestBody"]
    with pytest.raises(AssertionError, match="Evidence upload"):
        assert_evidence_upload_is_multipart(changed)


def test_evidence_list_operation_documents_id_paging_and_structured_errors(
    live_schema: dict[str, Any]
) -> None:
    operation = live_schema["paths"]["/tickets/{ticket_id}/evidence"]["get"]
    assert operation["operationId"] == "listEvidence"
    parameters = {parameter["name"]: parameter for parameter in operation["parameters"]}
    assert parameters["limit"]["schema"]["default"] == 50
    assert parameters["limit"]["schema"]["maximum"] == 100
    assert parameters["offset"]["schema"]["default"] == 0
    for status_code in ("401", "403", "404", "422", "500"):
        assert (
            operation["responses"][status_code]["content"]["application/json"]["schema"]
            == {"$ref": "#/components/schemas/ErrorResponse"}
        )


@pytest.mark.parametrize(
    "field", ["customer_id", "role", "status", "reviewer_id", "sender_role", "card_type"]
)
def test_request_body_check_resolves_refs_and_rejects_identity_fields(
    live_schema: dict[str, Any], field: str
) -> None:
    changed = deepcopy(live_schema)
    login_schema = changed["components"]["schemas"]["LoginRequest"]
    login_schema.setdefault("properties", {})[field] = {"type": "string"}
    with pytest.raises(AssertionError, match="Forbidden request-body fields"):
        assert_no_forbidden_request_fields(changed)


@pytest.mark.parametrize(
    "unsafe_value",
    [
        r"C:\Users\Example\secret.txt",
        "http://private.example.test:8100/api",
        "api_key=synthetic-secret-value-123",
    ],
)
def test_portability_check_rejects_paths_hosts_and_secrets(
    live_schema: dict[str, Any], unsafe_value: str
) -> None:
    changed = deepcopy(live_schema)
    changed["x-test-value"] = unsafe_value
    with pytest.raises(AssertionError, match="nonportable data"):
        assert_snapshot_is_portable(changed)


def test_snapshot_comparison_catches_in_memory_schema_changes(
    live_schema: dict[str, Any]
) -> None:
    saved = deepcopy(live_schema)
    added = deepcopy(live_schema)
    added["components"]["schemas"]["LoginRequest"]["properties"]["display_hint"] = {
        "type": "string"
    }
    with pytest.raises(AssertionError, match="Changed schema sections/components"):
        assert_snapshot_matches(added, saved)

    removed = deepcopy(live_schema)
    del removed["paths"]["/orders"]
    with pytest.raises(AssertionError, match="Removed operations"):
        assert_snapshot_matches(removed, saved)


def test_error_responses_use_structured_shape_and_422_stays_documented(
    live_schema: dict[str, Any]
) -> None:
    assert live_schema["components"]["schemas"]["ErrorResponse"]["properties"].keys() == {
        "error"
    }
    for path_item in live_schema["paths"].values():
        for operation in path_item.values():
            if "422" in operation["responses"]:
                assert operation["responses"]["422"]["content"]["application/json"]["schema"] == {
                    "$ref": "#/components/schemas/ErrorResponse"
                }
