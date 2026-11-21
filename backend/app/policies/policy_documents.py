"""Pure parsing and consistency checks for synthetic policy documents."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

REQUIRED_RULE_PARAMETER_NAMES = frozenset(
    {
        "return_window_days",
        "damage_report_window_hours",
        "approval_expiry_hours",
        "reconciliation_max_age_hours",
        "evidence_max_bytes",
        "evidence_allowed_types",
        "store_timezone",
        "currency",
    }
)
ALLOWED_CATEGORIES = frozenset({"order_status", "refund_request", "damaged_item"})
METADATA_PATTERN = re.compile(r"```json\n(?P<metadata>.*?)\n```", re.DOTALL)
SECTION_PATTERN = re.compile(r"^## (?P<reference>\d+)\. (?P<title>.+)$", re.MULTILINE)
TABLE_PATTERN = re.compile(r"^\| `(?P<name>[a-z_]+)` \| (?P<value>.+) \|$", re.MULTILINE)
NARRATIVE_PATTERNS = {
    "return_window_days": re.compile(r"within (?P<value>[\d,]+) calendar days"),
    "damage_report_window_hours": re.compile(r"within (?P<value>[\d,]+) hours of delivery"),
    "approval_expiry_hours": re.compile(r"expires after (?P<value>[\d,]+) hours"),
    "reconciliation_max_age_hours": re.compile(
        r"reconciliation age limit is (?P<value>[\d,]+) hours"
    ),
    "evidence_max_bytes": re.compile(
        r"maximum file size is [\d,]+ MB \((?P<value>[\d,]+) bytes\)"
    ),
}


@dataclass(frozen=True)
class PolicySection:
    """A numbered, citeable policy section."""

    reference: str
    content: str


@dataclass(frozen=True)
class PolicyDocument:
    """The document file expressed as trusted, structured policy data."""

    document_key: str
    version: str
    category: str
    effective_from: datetime
    effective_to: datetime | None
    source_reference: str
    rule_params: dict[str, object]
    sections: tuple[PolicySection, ...]
    text: str


def document_paths(documents_directory: Path) -> tuple[Path, ...]:
    """Return policy files in a stable order so ingest and tests are deterministic."""
    return tuple(sorted(documents_directory.glob("*.md")))


def parse_policy_file(path: Path) -> PolicyDocument:
    """Read a supplied synthetic policy file and validate its static structure."""
    return parse_policy_text(path.read_text(encoding="utf-8"), source_name=path.name)


def parse_policy_text(text: str, *, source_name: str) -> PolicyDocument:
    """Parse text without database or settings access so content checks stay unit-testable."""
    metadata_match = METADATA_PATTERN.search(text)
    if metadata_match is None:
        raise ValueError(f"{source_name}: JSON metadata block is required")
    metadata = _metadata_object(metadata_match.group("metadata"), source_name)
    rule_params = _rule_parameters(metadata, source_name)
    sections = _sections(text, source_name)
    return PolicyDocument(
        document_key=_required_string(metadata, "document_key", source_name),
        version=_required_string(metadata, "version", source_name),
        category=_category(metadata, source_name),
        effective_from=_timestamp(metadata, "effective_from", source_name),
        effective_to=_optional_timestamp(metadata, "effective_to", source_name),
        source_reference=_required_string(metadata, "source_reference", source_name),
        rule_params=rule_params,
        sections=sections,
        text=text,
    )


def validate_policy_document(document: PolicyDocument) -> None:
    """Reject policy text that disagrees with its versioned parameters or date range."""
    if document.effective_to is not None and document.effective_from >= document.effective_to:
        raise ValueError(f"{document.document_key}: effective_from must precede effective_to")
    table_values = _rule_parameter_table(document.text, document.document_key)
    if table_values != document.rule_params:
        raise ValueError(f"{document.document_key}: rule-parameter table disagrees with metadata")
    for name, pattern in NARRATIVE_PATTERNS.items():
        match = pattern.search(document.text)
        if match is None:
            raise ValueError(f"{document.document_key}: missing narrative value for {name}")
        value = int(match.group("value").replace(",", ""))
        if value != document.rule_params[name]:
            raise ValueError(f"{document.document_key}: narrative value disagrees for {name}")


def validate_policy_set(documents: tuple[PolicyDocument, ...]) -> None:
    """Validate each file and reject overlapping versions of the same document key."""
    for document in documents:
        validate_policy_document(document)
    for document_key in {document.document_key for document in documents}:
        _validate_no_overlap(
            tuple(document for document in documents if document.document_key == document_key)
        )


def _metadata_object(metadata_text: str, source_name: str) -> dict[str, Any]:
    try:
        metadata = json.loads(metadata_text)
    except json.JSONDecodeError as error:
        raise ValueError(f"{source_name}: invalid JSON metadata") from error
    if not isinstance(metadata, dict):
        raise ValueError(f"{source_name}: metadata must be an object")
    return metadata


def _required_string(metadata: dict[str, Any], name: str, source_name: str) -> str:
    value = metadata.get(name)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{source_name}: {name} must be a non-empty string")
    return value


def _category(metadata: dict[str, Any], source_name: str) -> str:
    category = _required_string(metadata, "category", source_name)
    if category not in ALLOWED_CATEGORIES:
        raise ValueError(f"{source_name}: category is invalid")
    return category


def _timestamp(metadata: dict[str, Any], name: str, source_name: str) -> datetime:
    value = _required_string(metadata, name, source_name)
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"{source_name}: {name} must be ISO-8601") from error
    if timestamp.tzinfo is None:
        raise ValueError(f"{source_name}: {name} must include a timezone")
    return timestamp


def _optional_timestamp(metadata: dict[str, Any], name: str, source_name: str) -> datetime | None:
    if metadata.get(name) is None:
        return None
    return _timestamp(metadata, name, source_name)


def _rule_parameters(metadata: dict[str, Any], source_name: str) -> dict[str, object]:
    parameters = metadata.get("rule_params")
    if not isinstance(parameters, dict) or set(parameters) != REQUIRED_RULE_PARAMETER_NAMES:
        raise ValueError(f"{source_name}: rule_params must contain exactly the required names")
    integer_names = {
        "return_window_days",
        "damage_report_window_hours",
        "approval_expiry_hours",
        "evidence_max_bytes",
    }
    if any(not isinstance(parameters[name], int) for name in integer_names):
        raise ValueError(f"{source_name}: numeric rule parameters must be integers")
    if not isinstance(parameters["evidence_allowed_types"], list) or not all(
        isinstance(item, str) for item in parameters["evidence_allowed_types"]
    ):
        raise ValueError(f"{source_name}: evidence_allowed_types must be a string list")
    if not isinstance(parameters["store_timezone"], str) or not isinstance(
        parameters["currency"], str
    ):
        raise ValueError(f"{source_name}: text rule parameters must be strings")
    return dict(parameters)


def _sections(text: str, source_name: str) -> tuple[PolicySection, ...]:
    matches = tuple(SECTION_PATTERN.finditer(text))
    if not matches:
        raise ValueError(f"{source_name}: numbered sections are required")
    sections: list[PolicySection] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        content = text[match.end() : end].strip()
        if not content:
            raise ValueError(f"{source_name}: section {match.group('reference')} is empty")
        sections.append(PolicySection(reference=match.group("reference"), content=content))
    return tuple(sections)


def _rule_parameter_table(text: str, document_key: str) -> dict[str, object]:
    values: dict[str, object] = {}
    for match in TABLE_PATTERN.finditer(text):
        try:
            values[match.group("name")] = json.loads(match.group("value"))
        except json.JSONDecodeError as error:
            raise ValueError(f"{document_key}: parameter table contains invalid JSON") from error
    if set(values) != REQUIRED_RULE_PARAMETER_NAMES:
        raise ValueError(f"{document_key}: parameter table must contain exactly the required names")
    return values


def _validate_no_overlap(documents: tuple[PolicyDocument, ...]) -> None:
    ordered = sorted(documents, key=lambda document: document.effective_from)
    for previous, current in zip(ordered, ordered[1:]):
        if previous.effective_to is None or current.effective_from < previous.effective_to:
            raise ValueError(f"{current.document_key}: policy versions overlap")
