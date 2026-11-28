from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterator, Mapping

from .execution_control import EvidenceKind, ExecutionRecord


def otlp_http_signal_endpoints(endpoint: str) -> tuple[str, str]:
    """Resolve one configured OTLP/HTTP endpoint into trace + metric endpoints."""
    value = endpoint.strip().rstrip("/")
    if not value:
        raise ValueError("OTEL_ENDPOINT_REQUIRED")
    if value.endswith("/v1/traces"):
        return value, value[: -len("/v1/traces")] + "/v1/metrics"
    if value.endswith("/v1/metrics"):
        return value[: -len("/v1/metrics")] + "/v1/traces", value
    return value + "/v1/traces", value + "/v1/metrics"


@dataclass(frozen=True)
class RuntimeTelemetry:
    tracer: Any
    run_events: Any
    failures: Any
    authoritative_completions: Any
    reconciliation_cases: Any
    trace_provider: Any | None = None
    meter_provider: Any | None = None

    @contextmanager
    def span(
        self,
        name: str,
        *,
        run_id: str = "",
        binding_id: str = "",
        provider: str = "",
        phase: str = "",
    ) -> Iterator[Any]:
        attributes: dict[str, str] = {}
        if run_id:
            attributes["hao.run.id"] = run_id
        if binding_id:
            attributes["hao.action.binding"] = binding_id
        if provider:
            attributes["hao.provider"] = provider
        if phase:
            attributes["hao.run.phase"] = phase
        with self.tracer.start_as_current_span(name, attributes=attributes) as span:
            yield span

    def record_run_event(
        self,
        event: str,
        *,
        phase: str,
        run_id: str = "",
        provider: str = "",
        failure_stage: str = "",
        failure_code: str = "",
    ) -> None:
        metric_attributes: dict[str, str] = {
            "hao.event": event,
            "hao.run.phase": phase or "UNKNOWN",
        }
        if provider:
            metric_attributes["hao.provider"] = provider
        if failure_stage:
            metric_attributes["hao.failure.stage"] = failure_stage
        self.run_events.add(1, metric_attributes)

        if failure_stage or failure_code:
            failure_attributes = dict(metric_attributes)
            if failure_code:
                # Failure codes are runtime-owned enums/codes, never provider/model payloads.
                failure_attributes["hao.failure.code"] = failure_code
            self.failures.add(1, failure_attributes)

        trace_attributes = dict(metric_attributes)
        if run_id:
            # IDs are high-cardinality and therefore trace-only.
            trace_attributes["hao.run.id"] = run_id
        if failure_code:
            trace_attributes["hao.failure.code"] = failure_code
        with self.tracer.start_as_current_span(
            f"hao.runtime.{event}",
            attributes=trace_attributes,
        ):
            pass

    def record_context_reasoning_observation(self, observation: Any) -> None:
        """Emit content-free context reasoning stage evidence on existing telemetry.

        Stage counts reuse the existing low-cardinality run-events counter. Run
        identity and the Runtime-owned decision code remain trace-only. Canonical
        semantic summaries, Hao user text, individual used refs and semantic or
        structural fingerprints are deliberately not accepted into telemetry.
        """
        stage_counts = (
            ("context_retrieved", int(observation.structural_ref_count)),
            ("context_admitted", int(observation.admitted_ref_count)),
            ("context_presented", 1 if observation.presented_to_model else 0),
            (
                "context_model_reported_used",
                int(observation.model_reported_used_count),
            ),
            (
                "context_deterministic_used",
                int(observation.deterministic_used_count),
            ),
            ("context_action_selected", 1 if observation.action_selected else 0),
        )
        for event, count in stage_counts:
            if count <= 0:
                continue
            self.run_events.add(
                count,
                {
                    "hao.event": event,
                    "hao.run.phase": "REASONING",
                },
            )

        trace_attributes: dict[str, Any] = {
            "hao.run.phase": "REASONING",
            "hao.reasoning.code": str(observation.code),
            "hao.context.retrieved.count": int(observation.structural_ref_count),
            "hao.context.admitted.count": int(observation.admitted_ref_count),
            "hao.context.presented": bool(observation.presented_to_model),
            "hao.context.model_reported_used.count": int(
                observation.model_reported_used_count
            ),
            "hao.context.deterministic_used.count": int(
                observation.deterministic_used_count
            ),
            "hao.context.action_selected": bool(observation.action_selected),
        }
        run_id = str(observation.run_id).strip()
        if run_id:
            trace_attributes["hao.run.id"] = run_id
        with self.tracer.start_as_current_span(
            "hao.runtime.context_reasoning",
            attributes=trace_attributes,
        ):
            pass

    def record_decision_event(
        self,
        event: str,
        record: ExecutionRecord,
        *,
        admission_code: str = "",
        completion_code: str = "",
        authoritative: bool | None = None,
    ) -> None:
        """Emit trace-only Decision Provenance without increasing metric cardinality.

        Decision IDs, policy fingerprints and run IDs are intentionally excluded
        from counters. Evidence is represented only as fixed-kind PASS counts;
        receipt IDs, provider payloads, model arguments and source content never
        enter telemetry through this API.
        """
        decision_id = record.decision_id.strip()
        policy_fingerprint = record.policy_fingerprint.strip()
        if not decision_id or not policy_fingerprint:
            # Observability must not change execution semantics for historical
            # workflows created before the provenance contract existed.
            return

        attributes: dict[str, Any] = {
            "hao.run.id": record.run_id,
            "hao.decision.id": decision_id,
            "hao.policy.fingerprint": policy_fingerprint,
            "hao.run.phase": record.phase.value,
        }
        action = record.action
        if action is not None and action.provider.strip():
            attributes["hao.provider"] = action.provider.strip()

        scoped_passes = tuple(
            receipt
            for receipt in record.evidence
            if receipt.passed
            and (
                action is None
                or not receipt.claim_scope.strip()
                or receipt.claim_scope.strip() == action.action_id
            )
        )
        for kind in EvidenceKind:
            attributes[f"hao.evidence.{kind.value.lower()}.count"] = sum(
                1 for receipt in scoped_passes if receipt.kind == kind
            )

        if admission_code.strip():
            attributes["hao.admission.code"] = admission_code.strip()
        if completion_code.strip():
            attributes["hao.completion.code"] = completion_code.strip()
        if authoritative is not None:
            attributes["hao.completion.authoritative"] = authoritative

        with self.tracer.start_as_current_span(
            f"hao.runtime.decision.{event}",
            attributes=attributes,
        ):
            pass

    def record_authoritative_completion(self) -> None:
        self.authoritative_completions.add(1)

    def record_reconciliation(
        self,
        *,
        kind: str,
        run_id: str = "",
        error_code: str = "",
    ) -> None:
        metric_attributes = {"hao.reconciliation.kind": kind}
        if error_code:
            metric_attributes["hao.failure.code"] = error_code
        self.reconciliation_cases.add(1, metric_attributes)

        trace_attributes = dict(metric_attributes)
        if run_id:
            trace_attributes["hao.run.id"] = run_id
        with self.tracer.start_as_current_span(
            "hao.runtime.reconciliation_opened",
            attributes=trace_attributes,
        ):
            pass

    def force_flush(self, timeout_millis: int = 2000) -> None:
        for provider in (self.trace_provider, self.meter_provider):
            if provider is None:
                continue
            flush = getattr(provider, "force_flush", None)
            if callable(flush):
                flush(timeout_millis=timeout_millis)

    def shutdown(self, timeout_millis: int = 2000) -> None:
        """Bounded exporter drain for Cloud Run SIGTERM handling."""
        self.force_flush(timeout_millis=timeout_millis)
        for provider in (self.trace_provider, self.meter_provider):
            if provider is None:
                continue
            shutdown = getattr(provider, "shutdown", None)
            if callable(shutdown):
                shutdown()


_ACTIVE_RUNTIME_TELEMETRY: RuntimeTelemetry | None = None


def active_runtime_telemetry() -> RuntimeTelemetry | None:
    """Return the telemetry instance already configured for this Runtime process."""
    return _ACTIVE_RUNTIME_TELEMETRY


def configure_runtime_telemetry(
    *,
    endpoint: str,
    role: str,
    region: str,
    environment: str = "production",
    release_id: str = "",
    deployment_id: str = "",
) -> RuntimeTelemetry:
    """Initialize OTLP/HTTP traces + metrics using a strict metadata allowlist.

    No model prompts, model outputs, action arguments, expected-state deltas,
    provider payloads, OAuth tokens, signing material, subject identifiers, or
    secret values are accepted by this API. High-cardinality run/decision IDs
    and policy fingerprints are span attributes only, never metric labels.
    """
    from opentelemetry import metrics, trace
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    trace_endpoint, metric_endpoint = otlp_http_signal_endpoints(endpoint)
    role = role.strip() or "unknown"
    region = region.strip() or "unknown"
    resource_attributes = {
        "service.name": f"hao-runtime-v2-{role}",
        "service.namespace": "hao-system",
        "deployment.environment.name": environment.strip() or "unknown",
        "cloud.region": region,
    }
    if release_id.strip():
        resource_attributes["service.version"] = release_id.strip()
    if deployment_id.strip():
        resource_attributes["service.instance.group"] = deployment_id.strip()
    resource = Resource.create(resource_attributes)

    trace_provider = TracerProvider(resource=resource)
    trace_provider.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(endpoint=trace_endpoint),
            max_queue_size=2048,
            max_export_batch_size=512,
            schedule_delay_millis=5000,
            export_timeout_millis=3000,
        )
    )
    trace.set_tracer_provider(trace_provider)

    metric_reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=metric_endpoint),
        export_interval_millis=30000,
        export_timeout_millis=3000,
    )
    meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
    metrics.set_meter_provider(meter_provider)

    tracer = trace_provider.get_tracer("hao.runtime.v2")
    meter = meter_provider.get_meter("hao.runtime.v2")
    telemetry = RuntimeTelemetry(
        tracer=tracer,
        run_events=meter.create_counter(
            "hao.runtime.run.events",
            unit="{event}",
            description="Runtime-owned controlled run state observations.",
        ),
        failures=meter.create_counter(
            "hao.runtime.failures",
            unit="{failure}",
            description="Typed Runtime v2 failures by stage/code.",
        ),
        authoritative_completions=meter.create_counter(
            "hao.runtime.authoritative_completions",
            unit="{completion}",
            description="Authoritative completion attestations committed.",
        ),
        reconciliation_cases=meter.create_counter(
            "hao.runtime.reconciliation_cases",
            unit="{case}",
            description="Reconciliation cases opened by typed ambiguity.",
        ),
        trace_provider=trace_provider,
        meter_provider=meter_provider,
    )
    global _ACTIVE_RUNTIME_TELEMETRY
    _ACTIVE_RUNTIME_TELEMETRY = telemetry
    return telemetry

# Issue #23: read-only classification of externally supplied native-client evidence.
# This is intentionally NOT a ChatGPT iOS/web interceptor, runtime permission
# boundary, persistence mechanism, or proof that an observation is authentic.
_NATIVE_REQUIRED = (
    "task_id", "mode", "client_surface", "observed_at",
    "execution_started", "tool_dispatch_observed", "tool_effect_state",
    "readback_observed", "terminal_message_observed", "native_error_class",
    "public_status_snapshot", "required_effect",
)
_NATIVE_SURFACES = frozenset(("ios", "web", "work", "controlled_runtime", "unknown"))
_NATIVE_ERRORS = frozenset(
    ("none", "stopped_thinking", "stream_interrupted", "timeout", "other")
)
_NATIVE_EFFECTS = frozenset(("none", "verified", "unknown"))
_NATIVE_PUBLIC_STATUS = frozenset(("operational", "incident", "unknown"))


def _native_evidence_problem(observation: Any) -> str | None:
    """Validate a supplied envelope before making any success/diagnosis claim."""
    if not isinstance(observation, Mapping):
        return "HOLD_EVIDENCE_ENVELOPE_MISSING"
    if any(key not in observation for key in _NATIVE_REQUIRED):
        return "HOLD_EVIDENCE_FIELDS_MISSING"
    if not isinstance(observation["task_id"], str) or not observation["task_id"].strip():
        return "HOLD_TASK_ID_MISSING"
    if observation["mode"] not in ("EXP", "FAM", "EXE", "INT", "SYS"):
        return "HOLD_MODE_INVALID"
    if not isinstance(observation["client_surface"], str) or observation["client_surface"] not in _NATIVE_SURFACES:
        return "HOLD_CLIENT_SURFACE_INVALID"
    for key in (
        "execution_started", "tool_dispatch_observed", "readback_observed",
        "terminal_message_observed", "required_effect",
    ):
        if type(observation[key]) is not bool:
            return "HOLD_BOOLEAN_EVIDENCE_INVALID"
    if not isinstance(observation["tool_effect_state"], str) or observation["tool_effect_state"] not in _NATIVE_EFFECTS:
        return "HOLD_EFFECT_STATE_INVALID"
    if not isinstance(observation["native_error_class"], str) or observation["native_error_class"] not in _NATIVE_ERRORS:
        return "HOLD_NATIVE_ERROR_INVALID"
    if not isinstance(observation["public_status_snapshot"], str) or observation["public_status_snapshot"] not in _NATIVE_PUBLIC_STATUS:
        return "HOLD_PUBLIC_STATUS_INVALID"
    stamp = observation["observed_at"]
    if not isinstance(stamp, str):
        return "HOLD_TIMEZONE_AWARE_TIMESTAMP_REQUIRED"
    try:
        dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return "HOLD_TIMEZONE_AWARE_TIMESTAMP_REQUIRED"
    if dt.tzinfo is None or dt.utcoffset() is None:
        return "HOLD_TIMEZONE_AWARE_TIMESTAMP_REQUIRED"
    if observation["tool_effect_state"] != "none" and not observation["tool_dispatch_observed"]:
        return "HOLD_DISPATCH_EFFECT_CONTRADICTION"
    if observation["readback_observed"] and observation["tool_effect_state"] == "none":
        return "HOLD_READBACK_EFFECT_CONTRADICTION"
    if not observation["execution_started"] and observation["tool_dispatch_observed"]:
        return "HOLD_DISPATCH_WITHOUT_EXECUTION"
    return None


def assess_native_completion(observation: Any) -> dict[str, Any]:
    """Derive one *scoped* outcome; no synthetic success or automatic write replay.

    Observations are untrusted input: caller must independently verify evidence
    refs and any real native terminal display. A controlled Runtime acknowledgement
    must never count as observed iOS/web/Work terminal delivery.
    """
    problem = _native_evidence_problem(observation)
    if problem:
        return {"status": problem, "automatic_write_replay_allowed": False}
    result = lambda status: {
        "status": status, "automatic_write_replay_allowed": False
    }
    effect = observation["tool_effect_state"]
    if effect == "unknown":
        return result("UNKNOWN_EFFECT")
    # When a consequential tool request was dispatched, a missing positive
    # effect/readback does NOT prove that the provider rejected the write.
    # A post-dispatch timeout must be reconciled at its original target.
    if (
        observation["required_effect"]
        and observation["tool_dispatch_observed"]
        and effect == "none"
    ):
        return result("UNKNOWN_EFFECT")
    if not observation["execution_started"]:
        return result("EXECUTION_FAILED")
    if (
        observation["native_error_class"] != "none"
        and effect == "none"
        and not observation["terminal_message_observed"]
    ):
        return result("EXECUTION_FAILED")
    if not observation["terminal_message_observed"]:
        return result("AMBIGUOUS_DELIVERY")
    if observation["native_error_class"] != "none":
        return result("AMBIGUOUS_DELIVERY")
    if observation["required_effect"] and not (
        effect == "verified" and observation["readback_observed"]
    ):
        return result("SCOPED_POSITIVE")
    if observation["client_surface"] in ("controlled_runtime", "unknown"):
        return result("SCOPED_POSITIVE")
    return result("COMPLETE_VERIFIED")


def assess_native_diagnostic_delta(
    previous: Any, current: Any, *, natural_use: bool = False
) -> dict[str, Any]:
    """Admit a new diagnostic only on a discriminating change or natural use.

    This is a pure decision aid, not an automatic test runner or incident
    causality assertion. New real-use evidence may be recorded without retest.
    """
    for item in (previous, current):
        problem = _native_evidence_problem(item)
        if problem:
            return {"status": problem}
    # An unrelated TASK cannot inherit the previous task's synthetic-retest
    # suppression or be counted as a new event in its diagnostic timeline.
    if previous["task_id"] != current["task_id"]:
        return {"status": "HOLD_DIFFERENT_TASK_BASELINE"}
    # Compare timezone-aware instants, not lexicographical timestamps or
    # a merely different string representation of the same event.
    before_time = datetime.fromisoformat(previous["observed_at"].replace("Z", "+00:00"))
    current_time = datetime.fromisoformat(current["observed_at"].replace("Z", "+00:00"))
    if (
        natural_use is True
        and current_time > before_time
        and isinstance(current.get("evidence_refs"), list)
        and any(isinstance(ref, str) and ref.strip() for ref in current["evidence_refs"])
    ):
        return {"status": "ADMIT_NATURAL_USE_EVIDENCE"}
    for field in (
        "client_surface", "model_version", "app_version",
        "tool_provider_version", "network_environment",
        "provider_telemetry_id", "native_error_class",
    ):
        before = previous.get(field)
        after = current.get(field)
        if isinstance(before, str) and before and isinstance(after, str) and after != before:
            return {"status": "ADMIT_MATERIAL_DELTA", "dimension": field}
    if (
        previous["tool_effect_state"] == "unknown"
        and current["tool_effect_state"] == "verified"
        and current["readback_observed"]
    ):
        return {"status": "ADMIT_MATERIAL_DELTA", "dimension": "effect_reconciliation"}
    if (
        previous["public_status_snapshot"] != current["public_status_snapshot"]
        and current.get("incident_time_correlation_verified") is True
    ):
        return {"status": "ADMIT_MATERIAL_DELTA", "dimension": "incident_status"}
    return {"status": "NO_MATERIAL_DELTA_DO_NOT_RETEST"}
