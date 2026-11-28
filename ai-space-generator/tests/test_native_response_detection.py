from src.native_response_detection import (
    ClientSurface,
    DetectionOutcome,
    NativeContinuationEvidence,
    NativeErrorClass,
    RequiredInputState,
    ToolEffectState,
    admit_diagnostic_retest,
    classify_native_outcome,
    reconcile_tool_effect_state,
)


def evidence(**overrides):
    values = dict(
        task_id="execution-surface-isolation",
        mode="SYS",
        client_surface=ClientSurface.IOS,
        observed_at="2026-09-24T17:00:00+08:00",
        execution_started=True,
        tool_dispatch_observed=True,
        tool_effect_state=ToolEffectState.VERIFIED,
        readback_observed=True,
        terminal_message_observed=False,
        native_error_class=NativeErrorClass.STREAM_INTERRUPTED,
        failure_signature="native-stream-interruption",
        environment_fingerprint="ios-current",
    )
    values.update(overrides)
    return NativeContinuationEvidence(**values)


# Fixture-only stand-in for an independent native-host observer. Production
# callers must validate this event with the actual native provider, not use a
# lambda that merely returns True or treat these fixture identifiers as real.
def native_delivery_fixture(sample):
    return (
        sample.task_id == "execution-surface-isolation"
        and sample.conversation_id == "fixture-conversation"
        and sample.native_terminal_ref == "native-terminal:fixture-message"
        and sample.native_terminal_ref in sample.evidence_refs
        and sample.client_surface in (ClientSurface.IOS, ClientSurface.WEB, ClientSurface.WORK)
    )


def bound_terminal_evidence(**overrides):
    values = dict(
        terminal_message_observed=True,
        native_error_class=NativeErrorClass.NONE,
        conversation_id="fixture-conversation",
        native_terminal_ref="native-terminal:fixture-message",
        evidence_refs=("native-terminal:fixture-message",),
    )
    values.update(overrides)
    return evidence(**values)


def test_missing_terminal_after_verified_readback_is_ambiguous_delivery():
    assert classify_native_outcome(evidence(), persistence_required=True) == DetectionOutcome.AMBIGUOUS_DELIVERY


def test_verified_terminal_and_required_readback_is_complete_verified():
    sample = bound_terminal_evidence()
    assert classify_native_outcome(
        sample, persistence_required=True, native_delivery_verifier=native_delivery_fixture,
    ) == DetectionOutcome.COMPLETE_VERIFIED


def test_missing_required_readback_fails_closed_even_with_terminal_message():
    sample = evidence(
        readback_observed=False,
        terminal_message_observed=True,
        native_error_class=NativeErrorClass.NONE,
    )
    assert classify_native_outcome(sample, persistence_required=True) == DetectionOutcome.UNKNOWN_EFFECT


def test_started_with_required_input_missing_cannot_complete_verified():
    sample = evidence(
        required_input_state=RequiredInputState.MISSING,
        terminal_message_observed=True,
        native_error_class=NativeErrorClass.NONE,
        failure_signature="required-input-timeout:encrypted-reference-chunks",
        evidence_refs=(
            "workflow_run:36285688704",
            "workflow_job:108525919367",
        ),
    )
    assert sample.required_input_state == RequiredInputState.MISSING
    assert classify_native_outcome(sample) == DetectionOutcome.AMBIGUOUS_DELIVERY


def test_missing_terminal_without_native_error_still_is_ambiguous_delivery():
    sample = evidence(native_error_class=NativeErrorClass.NONE)
    assert classify_native_outcome(sample) == DetectionOutcome.AMBIGUOUS_DELIVERY


def test_terminal_plus_native_error_is_not_positive_completion():
    sample = evidence(
        terminal_message_observed=True,
        native_error_class=NativeErrorClass.STREAM_INTERRUPTED,
    )
    assert classify_native_outcome(sample) == DetectionOutcome.AMBIGUOUS_DELIVERY


def test_not_started_without_error_is_execution_failed_not_positive():
    sample = evidence(
        execution_started=False,
        tool_dispatch_observed=False,
        tool_effect_state=ToolEffectState.NONE,
        readback_observed=False,
        terminal_message_observed=False,
        native_error_class=NativeErrorClass.NONE,
    )
    assert classify_native_outcome(sample) == DetectionOutcome.EXECUTION_FAILED


def test_turn_classifier_never_mints_scoped_positive_from_raw_turn_evidence():
    for execution_started in (False, True):
        for tool_effect_state in ToolEffectState:
            for readback_observed in (False, True):
                for terminal_message_observed in (False, True):
                    for native_error_class in NativeErrorClass:
                        for persistence_required in (False, True):
                            sample = evidence(
                                execution_started=execution_started,
                                tool_effect_state=tool_effect_state,
                                readback_observed=readback_observed,
                                terminal_message_observed=terminal_message_observed,
                                native_error_class=native_error_class,
                            )
                            assert (
                                classify_native_outcome(
                                    sample,
                                    persistence_required=persistence_required,
                                )
                                != DetectionOutcome.SCOPED_POSITIVE
                            )


def test_unknown_consequential_effect_fails_closed_before_delivery_classification():
    sample = evidence(tool_effect_state=ToolEffectState.UNKNOWN)
    assert classify_native_outcome(sample, persistence_required=True) == DetectionOutcome.UNKNOWN_EFFECT


def test_conflicting_effect_evidence_fails_closed_to_unknown_effect():
    reconciled = reconcile_tool_effect_state(effect_exists=False, verified=True)
    assert reconciled == ToolEffectState.UNKNOWN

    sample = evidence(
        tool_effect_state=reconciled,
        terminal_message_observed=True,
        native_error_class=NativeErrorClass.NONE,
    )
    assert classify_native_outcome(sample, effect_required=True) == DetectionOutcome.UNKNOWN_EFFECT


def test_effect_required_cannot_complete_without_verified_effect():
    sample = evidence(
        tool_effect_state=ToolEffectState.NONE,
        terminal_message_observed=True,
        native_error_class=NativeErrorClass.NONE,
    )
    assert classify_native_outcome(sample, effect_required=True) == DetectionOutcome.AMBIGUOUS_DELIVERY


def test_same_surface_signature_and_environment_blocks_synthetic_retest():
    decision = admit_diagnostic_retest(evidence(), evidence())
    assert decision.allowed is False
    assert decision.code == "NO_MATERIAL_DELTA_DO_NOT_RETEST"


def test_different_client_surface_is_material_delta():
    decision = admit_diagnostic_retest(
        evidence(),
        evidence(client_surface=ClientSurface.WEB),
    )
    assert decision.allowed is True
    assert "client_surface" in decision.basis


def test_natural_use_recurrence_is_admitted_without_forcing_synthetic_delta():
    decision = admit_diagnostic_retest(
        evidence(),
        evidence(observed_at="2026-09-24T17:30:00+08:00"),
        natural_use_recurrence=True,
    )
    assert decision.allowed is True
    assert decision.code == "NATURAL_USE_EVIDENCE_ADMITTED"


def test_green_public_status_does_not_erase_field_failure():
    sample = evidence(public_status_snapshot="operational")
    assert classify_native_outcome(sample, persistence_required=True) == DetectionOutcome.AMBIGUOUS_DELIVERY


def test_controlled_runtime_surface_does_not_imply_native_field_delivery():
    sample = evidence(
        client_surface=ClientSurface.CONTROLLED_RUNTIME,
        terminal_message_observed=False,
    )
    assert classify_native_outcome(sample) == DetectionOutcome.AMBIGUOUS_DELIVERY


def test_post_dispatch_unverified_consequential_effect_is_not_execution_failed():
    sample = evidence(
        tool_effect_state=ToolEffectState.NONE,
        readback_observed=False,
        terminal_message_observed=False,
        native_error_class=NativeErrorClass.TIMEOUT,
    )
    assert classify_native_outcome(sample, effect_required=True) == DetectionOutcome.UNKNOWN_EFFECT


def test_pre_dispatch_failure_remains_execution_failed():
    sample = evidence(
        execution_started=False, tool_dispatch_observed=False,
        tool_effect_state=ToolEffectState.NONE,
        readback_observed=False, terminal_message_observed=False,
    )
    assert classify_native_outcome(sample, effect_required=True) == DetectionOutcome.EXECUTION_FAILED


def test_dispatched_tool_with_never_started_execution_is_unknown_effect():
    sample = evidence(
        execution_started=False,
        tool_effect_state=ToolEffectState.VERIFIED,
    )
    assert classify_native_outcome(sample) == DetectionOutcome.UNKNOWN_EFFECT


def test_different_task_cannot_inherit_diagnostic_dedupe_or_natural_admission():
    previous = evidence()
    proposed = evidence(task_id="ROOM_20PHOTOS_SPATIAL_RECONSTRUCTION")
    assert admit_diagnostic_retest(previous, proposed).code == "DIFFERENT_TASK_BASELINE"
    assert admit_diagnostic_retest(
        previous, proposed, natural_use_recurrence=True,
    ).allowed is False


def test_public_status_change_alone_does_not_trigger_synthetic_retest():
    baseline = evidence(public_status_snapshot="operational")
    uncorrelated = evidence(public_status_snapshot="incident")
    assert admit_diagnostic_retest(
        baseline, uncorrelated,
    ).code == "NO_MATERIAL_DELTA_DO_NOT_RETEST"
    correlated = evidence(
        public_status_snapshot="incident",
        public_status_time_correlation_verified=True,
    )
    decision = admit_diagnostic_retest(baseline, correlated)
    assert decision.allowed is True
    assert "public_status_correlated" in decision.basis


def test_corrupt_boolean_strings_cannot_mint_native_completion():
    for field in (
        "execution_started", "tool_dispatch_observed",
        "readback_observed", "terminal_message_observed",
    ):
        values = {
            "terminal_message_observed": True,
            "native_error_class": NativeErrorClass.NONE,
            field: "false",
        }
        sample = evidence(**values)
        assert classify_native_outcome(sample) == DetectionOutcome.UNKNOWN_EFFECT


def test_invalid_effect_and_client_surface_are_unknown_not_positive():
    for field, value in (
        ("tool_effect_state", []),
        ("client_surface", []),
        ("native_error_class", {}),
        ("required_input_state", {}),
    ):
        values = {
            "terminal_message_observed": True,
            "native_error_class": NativeErrorClass.NONE,
            field: value,
        }
        sample = evidence(**values)
        assert classify_native_outcome(sample) == DetectionOutcome.UNKNOWN_EFFECT


def test_naive_or_unparseable_native_observation_time_fails_closed():
    for timestamp in ("2026-11-28T17:00:00", "not-a-timestamp"):
        sample = evidence(
            observed_at=timestamp,
            terminal_message_observed=True,
            native_error_class=NativeErrorClass.NONE,
        )
        assert classify_native_outcome(sample) == DetectionOutcome.UNKNOWN_EFFECT


def test_controlled_runtime_terminal_cannot_mint_native_complete():
    sample = evidence(
        client_surface=ClientSurface.CONTROLLED_RUNTIME,
        terminal_message_observed=True,
        native_error_class=NativeErrorClass.NONE,
    )
    assert classify_native_outcome(sample, persistence_required=True) == DetectionOutcome.AMBIGUOUS_DELIVERY
    assert classify_native_outcome(
        evidence(
            client_surface=ClientSurface.UNKNOWN,
            terminal_message_observed=True,
            native_error_class=NativeErrorClass.NONE,
        ), persistence_required=True,
    ) == DetectionOutcome.AMBIGUOUS_DELIVERY


def test_verified_effect_without_dispatched_tool_cannot_mint_completion():
    sample = evidence(
        tool_dispatch_observed=False,
        tool_effect_state=ToolEffectState.VERIFIED,
        terminal_message_observed=True,
        native_error_class=NativeErrorClass.NONE,
    )
    assert classify_native_outcome(sample, persistence_required=True, effect_required=True) == DetectionOutcome.UNKNOWN_EFFECT


def test_real_native_surface_with_terminal_and_readback_still_whitelisted():
    for surface in (ClientSurface.IOS, ClientSurface.WEB, ClientSurface.WORK):
        sample = bound_terminal_evidence(client_surface=surface)
        assert classify_native_outcome(
            sample, persistence_required=True, effect_required=True,
            native_delivery_verifier=native_delivery_fixture,
        ) == DetectionOutcome.COMPLETE_VERIFIED


def test_native_completion_needs_independent_bound_verifier():
    sample = bound_terminal_evidence()
    # Complete-looking caller data alone is not evidence of native delivery.
    assert classify_native_outcome(sample) == DetectionOutcome.AMBIGUOUS_DELIVERY
    assert classify_native_outcome(evidence(
        terminal_message_observed=True, native_error_class=NativeErrorClass.NONE,
        tool_dispatch_observed=False, tool_effect_state=ToolEffectState.NONE,
        readback_observed=False,
    )) == DetectionOutcome.AMBIGUOUS_DELIVERY
    for corrupt in (
        bound_terminal_evidence(conversation_id=""),
        bound_terminal_evidence(conversation_id="other-conversation"),
        bound_terminal_evidence(native_terminal_ref=""),
        bound_terminal_evidence(evidence_refs=("workflow-only:fixture",)),
    ):
        assert classify_native_outcome(
            corrupt, native_delivery_verifier=native_delivery_fixture,
        ) == DetectionOutcome.AMBIGUOUS_DELIVERY


def test_native_verifier_unavailable_failure_and_nonbool_fail_closed():
    sample = bound_terminal_evidence()
    def unavailable(_sample):
        raise RuntimeError("native host unavailable")
    for verifier in (None, unavailable, lambda _e: "true", lambda _e: None):
        assert classify_native_outcome(
            sample, native_delivery_verifier=verifier,
        ) == DetectionOutcome.AMBIGUOUS_DELIVERY


def test_native_surface_string_label_is_not_a_valid_provider_observation():
    sample = bound_terminal_evidence(client_surface="ios")
    assert classify_native_outcome(
        sample, native_delivery_verifier=native_delivery_fixture,
    ) == DetectionOutcome.UNKNOWN_EFFECT


def test_diagnostic_retest_rejects_corrupt_or_truthy_inputs():
    base = evidence()
    corrupt_proposals = (
        evidence(tool_effect_state=None),
        evidence(provider_trace_available="false"),
        evidence(public_status_time_correlation_verified="true"),
        evidence(client_surface="work"),
        evidence(environment_fingerprint=None),
        evidence(evidence_refs=["trace"]),
        evidence(observed_at="yesterday"),
    )
    for proposed in corrupt_proposals:
        result = admit_diagnostic_retest(base, proposed)
        assert not result.allowed
        assert result.code == "INVALID_DIAGNOSTIC_EVIDENCE"
    for flag in ("false", "true", 1, None):
        result = admit_diagnostic_retest(base, base, natural_use_recurrence=flag)
        assert result.code == "INVALID_DIAGNOSTIC_EVIDENCE"
        assert not result.allowed


def test_invalid_old_baseline_cannot_mint_synthetic_delta():
    proposed = evidence(provider_trace_available=True)
    previous = evidence(tool_effect_state=None)
    assert admit_diagnostic_retest(previous, proposed).code == "INVALID_DIAGNOSTIC_EVIDENCE"
    assert not admit_diagnostic_retest(previous, proposed).allowed
