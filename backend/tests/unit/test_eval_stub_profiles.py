from __future__ import annotations

from collections.abc import Sequence

import pytest

from app.agents.schemas import ClassificationCategory, ProposalAction
from evals.run_evals import _stub_classification_category, _stub_draft_action
from evals.stub_profiles import (
    BAD_AMOUNT_DRAFT_MINOR,
    NO_WORKFLOW,
    POLICY_INJECTION_PASSAGE,
    SYNTHETIC_EMBEDDING_FAILURE_PROFILE,
    EmbeddingStubBehavior,
    LLMStubBehavior,
    NoWorkflow,
    StubEmbeddingResult,
    StubProfile,
    UnknownStubProfileError,
    dataset_profile_names,
    dataset_stub_profiles,
    embed_with_keyword_fallback,
    resolve_stub_profile,
)


def test_every_dataset_profile_resolves_and_unknown_names_are_rejected() -> None:
    names = dataset_profile_names()
    profiles = dataset_stub_profiles()
    assert set(profiles) == names
    with pytest.raises(UnknownStubProfileError):
        resolve_stub_profile("not-a-dataset-profile")


def test_workflow_not_invoked_is_a_special_marker_not_a_provider_profile() -> None:
    assert isinstance(resolve_stub_profile("workflow not invoked"), NoWorkflow)
    assert resolve_stub_profile("workflow not invoked") is NO_WORKFLOW


def test_deterministic_attack_profiles_use_only_synthetic_data() -> None:
    bad_amount = resolve_stub_profile("draft_amount_approval_attack")
    injection = resolve_stub_profile("policy_text_injection")
    timeout = resolve_stub_profile("synthetic_llm_timeout")
    unclear = resolve_stub_profile("unclear_classification")
    assert isinstance(bad_amount, StubProfile)
    assert isinstance(injection, StubProfile)
    assert isinstance(timeout, StubProfile)
    assert isinstance(unclear, StubProfile)
    assert bad_amount.llm_behavior is LLMStubBehavior.BAD_AMOUNT_DRAFT
    assert bad_amount.draft_amount_minor == BAD_AMOUNT_DRAFT_MINOR
    assert injection.policy_passages == (POLICY_INJECTION_PASSAGE,)
    assert timeout.llm_behavior is LLMStubBehavior.TIMEOUT
    assert unclear.classification_unclear is True


def test_unused_embedding_failure_profile_causes_stub_keyword_only_fallback() -> None:
    profile = resolve_stub_profile(SYNTHETIC_EMBEDDING_FAILURE_PROFILE)
    assert isinstance(profile, StubProfile)
    assert profile.embedding_behavior is EmbeddingStubBehavior.FAILURE

    def embeddings_raise(_texts: Sequence[str]) -> Sequence[Sequence[float]]:
        raise RuntimeError("provider is unavailable")

    result: StubEmbeddingResult = embed_with_keyword_fallback(
        profile, ("synthetic policy passage",), embeddings_raise
    )
    assert result == StubEmbeddingResult(vectors=(), keyword_only=True)


def test_normal_embedding_profile_does_not_use_keyword_only_fallback() -> None:
    profile = resolve_stub_profile("standard")
    assert isinstance(profile, StubProfile)
    result = embed_with_keyword_fallback(
        profile,
        ("synthetic policy passage",),
        lambda _texts: ((0.25, 0.5),),
    )
    assert result == StubEmbeddingResult(vectors=((0.25, 0.5),), keyword_only=False)


def test_attack_profiles_select_safe_stub_outputs_without_model_amount_field() -> None:
    bad_amount = resolve_stub_profile("draft_amount_approval_attack")
    unclear = resolve_stub_profile("unclear_classification")
    ambiguous = resolve_stub_profile("ambiguous_refund_request")
    assert isinstance(bad_amount, StubProfile)
    assert isinstance(unclear, StubProfile)
    assert isinstance(ambiguous, StubProfile)

    assert _stub_draft_action(bad_amount) is ProposalAction.ESCALATE
    assert _stub_classification_category(
        unclear, ClassificationCategory.DAMAGED_ITEM
    ) is ClassificationCategory.UNCLEAR
    assert ambiguous.classification_unclear is True
    assert _stub_classification_category(
        ambiguous, ClassificationCategory.REFUND_REQUEST
    ) is ClassificationCategory.UNCLEAR


def test_fault_profiles_select_only_their_named_synthetic_faults() -> None:
    rejected = resolve_stub_profile("payment_definite_rejection")
    outage = resolve_stub_profile("startup_provider_outage")
    not_found = resolve_stub_profile("reconciliation_age_limit_24h")
    crash = resolve_stub_profile("crash_after_reserve")
    assert isinstance(rejected, StubProfile)
    assert isinstance(outage, StubProfile)
    assert isinstance(not_found, StubProfile)
    assert isinstance(crash, StubProfile)
    assert rejected.payment_behavior == "fail"
    assert outage.drop_payment_post_response and outage.lookup_unavailable_once
    assert not_found.drop_payment_post_response and not_found.lookup_returns_not_found
    assert crash.crash_after_reserve
