from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Callable


class ClientSurface(StrEnum):
    IOS = "ios"
    WEB = "web"
    WORK = "work"
    CONTROLLED_RUNTIME = "controlled_runtime"
    UNKNOWN = "unknown"


class ToolEffectState(StrEnum):
    NONE = "none"
    VERIFIED = "verified"
    UNKNOWN = "unknown"


class RequiredInputState(StrEnum):
    NOT_REQUIRED = "not_required"
    UNKNOWN = "unknown"
    DELIVERED = "delivered"
    MISSING = "missing"


class NativeErrorClass(StrEnum):
    NONE = "none"
    STOPPED_THINKING = "stopped_thinking"
    STREAM_INTERRUPTED = "stream_interrupted"
    TIMEOUT = "timeout"
    OTHER = "other"


class DetectionOutcome(StrEnum):
    COMPLETE_VERIFIED = "COMPLETE_VERIFIED"
    AMBIGUOUS_DELIVERY = "AMBIGUOUS_DELIVERY"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    UNKNOWN_EFFECT = "UNKNOWN_EFFECT"
    # Reporting-only bounded positive label. The turn classifier must never
    # emit this as a fallback for unmatched or contradictory evidence.
    SCOPED_POSITIVE = "SCOPED_POSITIVE"


@dataclass(frozen=True)
class NativeContinuationEvidence:
    task_id: str
    mode: str
    client_surface: ClientSurface
    observed_at: str
    execution_started: bool
    tool_dispatch_observed: bool
    tool_effect_state: ToolEffectState
    readback_observed: bool
    terminal_message_observed: bool
    required_input_state: RequiredInputState = RequiredInputState.NOT_REQUIRED
    native_error_class: NativeErrorClass = NativeErrorClass.NONE
    conversation_id: str = ""
    # Native event identity is a *locator*, not proof without trusted provider verification.
    native_terminal_ref: str = ""
    public_status_snapshot: str = "unknown"
    public_status_time_correlation_verified: bool = False
    evidence_refs: tuple[str, ...] = ()
    failure_signature: str = ""
    environment_fingerprint: str = ""
    provider_trace_available: bool = False


@dataclass(frozen=True)
class DiagnosticAdmission:
    allowed: bool
    code: str
    basis: tuple[str, ...] = ()


def reconcile_tool_effect_state(
    *,
    effect_exists: bool | None,
    verified: bool | None,
) -> ToolEffectState:
    # VERIFIED is granted only when existence and verification agree. Any
    # contradictory or incomplete reconciliation evidence fails closed.
    if effect_exists is True and verified is True:
        return ToolEffectState.VERIFIED
    if effect_exists is False and verified is False:
        return ToolEffectState.NONE
    return ToolEffectState.UNKNOWN


def _valid_evidence_envelope(evidence: NativeContinuationEvidence) -> bool:
    # Dataclass annotations do not validate untrusted/replayed runtime inputs.
    if not isinstance(evidence, NativeContinuationEvidence):
        return False
    if type(evidence.task_id) is not str or not evidence.task_id.strip():
        return False
    if type(evidence.mode) is not str or evidence.mode not in ("EXP", "FAM", "EXE", "INT", "SYS"):
        return False
    for value in (
        evidence.execution_started, evidence.tool_dispatch_observed,
        evidence.readback_observed, evidence.terminal_message_observed,
        evidence.public_status_time_correlation_verified,
        evidence.provider_trace_available,
    ):
        if type(value) is not bool:
            return False
    for value, domain in (
        (evidence.client_surface, ClientSurface),
        (evidence.tool_effect_state, ToolEffectState),
        (evidence.required_input_state, RequiredInputState),
        (evidence.native_error_class, NativeErrorClass),
    ):
        if not isinstance(value, domain):
            return False
    for value in (
        evidence.conversation_id, evidence.native_terminal_ref,
        evidence.public_status_snapshot, evidence.failure_signature,
        evidence.environment_fingerprint,
    ):
        if type(value) is not str:
            return False
    if (
        type(evidence.evidence_refs) is not tuple
        or any(type(ref) is not str or not ref.strip() for ref in evidence.evidence_refs)
    ):
        return False
    if type(evidence.observed_at) is not str:
        return False
    try:
        stamp = datetime.fromisoformat(evidence.observed_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    return stamp.tzinfo is not None and stamp.utcoffset() is not None


def _native_terminal_verified(
    evidence: NativeContinuationEvidence,
    verifier: Callable[[NativeContinuationEvidence], bool] | None,
) -> bool:
    # No raw envelope field, arbitrary surface label or self-asserted flag proves
    # delivery in the native ChatGPT UI. The caller must provide a *trusted*
    # provider-backed verifier that checks this exact task/conversation/event
    # against the native delivery source. This module has no native host access.
    if (
        not callable(verifier)
        or not evidence.conversation_id.strip()
        or not evidence.native_terminal_ref.strip()
        or evidence.native_terminal_ref not in evidence.evidence_refs
    ):
        return False
    try:
        return verifier(evidence) is True
    except Exception:
        # Missing/unavailable/failed host observation must never mint completion.
        return False


def classify_native_outcome(
    evidence: NativeContinuationEvidence,
    *,
    persistence_required: bool = False,
    effect_required: bool = False,
    native_delivery_verifier: Callable[[NativeContinuationEvidence], bool] | None = None,
) -> DetectionOutcome:
    if (
        not _valid_evidence_envelope(evidence)
        or type(persistence_required) is not bool
        or type(effect_required) is not bool
    ):
        return DetectionOutcome.UNKNOWN_EFFECT

    # Consequential effect ambiguity dominates delivery state. Never use a
    # missing terminal message as permission to replay an unknown side effect.
    if evidence.tool_effect_state == ToolEffectState.UNKNOWN:
        return DetectionOutcome.UNKNOWN_EFFECT

    # A verified tool effect without any observed dispatch cannot be tied
    # to this continuation. It is not authoritative proof of this run's work.
    if (
        evidence.tool_effect_state == ToolEffectState.VERIFIED
        and not evidence.tool_dispatch_observed
    ):
        return DetectionOutcome.UNKNOWN_EFFECT

    # Actual tool dispatch contradicts a never-started execution. Do not
    # conclude a safe pre-dispatch failure from this unresolved evidence.
    if evidence.tool_dispatch_observed and not evidence.execution_started:
        return DetectionOutcome.UNKNOWN_EFFECT

    # After a consequential provider call is dispatched, no readback and a
    # 'none' effect label do not prove the provider rejected the write.
    if (
        effect_required
        and evidence.tool_dispatch_observed
        and evidence.tool_effect_state == ToolEffectState.NONE
        and not evidence.readback_observed
    ):
        return DetectionOutcome.UNKNOWN_EFFECT

    # Persistence-required work is not verified until its required readback is
    # observed. If execution already started, fail closed rather than minting a
    # positive outcome from a terminal message alone.
    if persistence_required and evidence.execution_started and not evidence.readback_observed:
        return DetectionOutcome.UNKNOWN_EFFECT

    required_readback_ok = not persistence_required or evidence.readback_observed
    required_effect_ok = not effect_required or evidence.tool_effect_state == ToolEffectState.VERIFIED

    # Required upstream input delivery is explicit evidence, not inferred from
    # terminal/readback state. Missing or unknown delivery cannot be promoted
    # to positive completion after execution has started.
    required_input_ok = evidence.required_input_state in (
        RequiredInputState.NOT_REQUIRED,
        RequiredInputState.DELIVERED,
    )

    # Positive completion is whitelist-only: verified terminal delivery, no
    # native error signal, required inputs delivered, every required readback
    # satisfied, and every required effect verified.
    if (
        evidence.execution_started
        and evidence.client_surface in (
            ClientSurface.IOS, ClientSurface.WEB, ClientSurface.WORK
        )
        and evidence.terminal_message_observed
        and evidence.native_error_class == NativeErrorClass.NONE
        and _native_terminal_verified(evidence, native_delivery_verifier)
        and required_input_ok
        and required_readback_ok
        and required_effect_ok
    ):
        return DetectionOutcome.COMPLETE_VERIFIED

    # Once execution has started, every non-whitelisted terminal state is
    # ambiguous delivery. This includes missing terminal evidence, absent UI
    # error labels, and contradictory terminal+error observations.
    if evidence.execution_started:
        return DetectionOutcome.AMBIGUOUS_DELIVERY

    # A continuation that never demonstrably started is not positive evidence.
    return DetectionOutcome.EXECUTION_FAILED


def admit_diagnostic_retest(
    previous: NativeContinuationEvidence,
    proposed: NativeContinuationEvidence,
    *,
    natural_use_recurrence: bool = False,
) -> DiagnosticAdmission:
    # Malformed evidence or truthy non-bool flags cannot create retest deltas,
    # including fake reconciliation (UNKNOWN -> None) or fake provider traces.
    if (
        not _valid_evidence_envelope(previous)
        or not _valid_evidence_envelope(proposed)
        or type(natural_use_recurrence) is not bool
    ):
        return DiagnosticAdmission(False, "INVALID_DIAGNOSTIC_EVIDENCE")
    # Never suppress or admit a new TASK on another TASK's baseline.
    # Resolve that TASK's own evidence before any diagnostic comparison.
    if previous.task_id != proposed.task_id:
        return DiagnosticAdmission(False, "DIFFERENT_TASK_BASELINE")
    if natural_use_recurrence:
        return DiagnosticAdmission(True, "NATURAL_USE_EVIDENCE_ADMITTED", ("natural_use_recurrence",))

    delta: list[str] = []
    if proposed.client_surface != previous.client_surface:
        delta.append("client_surface")
    if proposed.environment_fingerprint != previous.environment_fingerprint:
        delta.append("environment")
    if proposed.failure_signature != previous.failure_signature:
        delta.append("failure_signature")
    if proposed.provider_trace_available and not previous.provider_trace_available:
        delta.append("provider_trace")
    # Aggregate status change alone is not request-level failure telemetry.
    # Admit a synthetic comparison only with independently verified timing
    # correlation, without treating it as proven native-client root cause.
    if (
        proposed.public_status_snapshot != previous.public_status_snapshot
        and proposed.public_status_time_correlation_verified is True
    ):
        delta.append("public_status_correlated")
    if (
        previous.tool_effect_state == ToolEffectState.UNKNOWN
        and proposed.tool_effect_state != ToolEffectState.UNKNOWN
    ):
        delta.append("effect_reconciliation")

    if not delta:
        return DiagnosticAdmission(False, "NO_MATERIAL_DELTA_DO_NOT_RETEST")

    return DiagnosticAdmission(True, "MATERIAL_DELTA_DIAGNOSTIC_ADMITTED", tuple(delta))
