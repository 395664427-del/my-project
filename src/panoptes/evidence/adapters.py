"""043 T065: deterministic provider-result → typed Observation adapters.

The adapters only normalize facts supplied by the caller.  They never decode a
frame, invoke a provider, invent a timestamp/ROI, or turn an unavailable result
into a successful empty observation.  Measurement tools produce both a
``tool_output`` Observation (the immutable raw output) and a T014 Measurement;
this keeps the frozen 043 Observation contract unchanged.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

from .graph import (
    Acquisition,
    ArtifactRef,
    Measurement,
    MeasurementTarget,
    MethodRef,
    ModelQuote,
    Observation,
    ObservationPayload,
    ObservationValidity,
    ObservedInstant,
    ROI,
    Reason,
    SourceFrameLocator,
    Window,
)

ObservationKind = Literal[
    "visual", "detection", "tracking", "ocr", "asr", "retrieval", "human", "tool_output"
]


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, allow_nan=False)


def _raw_dict(result: Any) -> dict[str, Any]:
    if result is None:
        return {}
    if isinstance(result, Mapping):
        return dict(result)
    if hasattr(result, "model_dump"):
        return dict(result.model_dump(mode="json"))
    if isinstance(result, str):
        return {"text": result}
    raise TypeError("provider result must be a mapping, string, or pydantic model")


def _method_ref(raw: Mapping[str, Any], method: Any) -> MethodRef:
    if isinstance(method, MethodRef):
        return method
    source = dict(method) if isinstance(method, Mapping) else {}
    if not source and isinstance(raw.get("method"), Mapping):
        source = dict(raw["method"])
    capability_id = str(
        source.get("capability_id")
        or (method if isinstance(method, str) else "")
        or (raw.get("method") if isinstance(raw.get("method"), str) else "")
        or raw.get("capability_id")
        or "tool.unknown"
    )
    capability_version = str(
        source.get("capability_version")
        or source.get("version")
        or raw.get("capability_version")
        or raw.get("method_version")
        or raw.get("version")
        or "unversioned"
    )
    provider_id = str(
        source.get("provider_id") or raw.get("provider_id") or raw.get("method_owner") or capability_id
    )
    provider_version = str(
        source.get("provider_version") or raw.get("provider_version") or capability_version
    )
    parameters = raw.get("parameters", raw.get("params", {}))
    parameters_hash = str(
        source.get("parameters_hash")
        or source.get("params_hash")
        or raw.get("parameters_hash")
        or raw.get("params_hash")
        or hashlib.sha256(_canonical(parameters).encode("utf-8")).hexdigest()
    )
    return MethodRef(
        capability_id=capability_id,
        capability_version=capability_version,
        provider_id=provider_id,
        provider_version=provider_version,
        parameters_hash=parameters_hash,
    )


def _times(raw: Mapping[str, Any], timestamps: Sequence[Any] | None) -> list[Any]:
    values: Any = timestamps
    if values is None:
        values = raw.get("timestamps", raw.get("times"))
    if values is None and isinstance(raw.get("per_frame"), Sequence):
        values = [item.get("t") for item in raw["per_frame"] if isinstance(item, Mapping)]
    if values is None and isinstance(raw.get("segments"), Sequence):
        values = [
            item.get("start", item.get("t_start"))
            for item in raw["segments"]
            if isinstance(item, Mapping)
        ]
    result = [item for item in (values or []) if item is not None]
    if not result:
        raise ValueError("timestamps_required: actual observation times must be supplied")
    return result


def _instants(
    observation_id: str,
    raw: Mapping[str, Any],
    timestamps: Sequence[Any] | None,
    source_frames: Sequence[Any] | None,
) -> list[ObservedInstant]:
    times = _times(raw, timestamps)
    frames: Any = source_frames
    if frames is None:
        frames = raw.get("source_frames")
    if frames is None and raw.get("source_frame") is not None:
        frames = [raw["source_frame"]]
    if frames is not None and len(frames) != len(times):
        raise ValueError("source_frames must align one-to-one with timestamps")
    points: list[ObservedInstant] = []
    for index, value in enumerate(times):
        item = dict(value) if isinstance(value, Mapping) else {"t": value}
        frame = frames[index] if frames is not None else item.get("source_frame")
        if frame is not None and not isinstance(frame, SourceFrameLocator):
            frame = SourceFrameLocator.model_validate(frame)
        points.append(ObservedInstant(
            t=float(item["t"]),
            frame_no=item.get("frame_no"),
            observation_id=observation_id,
            source_frame=frame,
        ))
    return points


def _validity(
    raw: Mapping[str, Any],
    explicit: Any,
) -> tuple[ObservationValidity, str]:
    failure = raw.get("available") is False or raw.get("ok") is False or bool(raw.get("error"))
    value = explicit if explicit is not None else raw.get("validity")
    if isinstance(value, ObservationValidity):
        validity = value
    else:
        source = dict(value) if isinstance(value, Mapping) else {}
        state = str(source.get("state") or value or ("invalid" if failure else "valid"))
        if str(raw.get("readability") or "") == "blurry" and explicit is None and raw.get("validity") is None:
            state = "unknown"
        if failure:
            state = "invalid"
        reason = source.get("reason_code") or raw.get("reason_code")
        if state == "invalid" and not reason:
            reason = "observation_invalid"
        validity = ObservationValidity(state=state, reason_code=reason)
    return validity, "failed" if failure else ""


def _semantic_status(
    kind: ObservationKind,
    raw: Mapping[str, Any],
    validity: ObservationValidity,
    failure: str,
    explicit: str | None,
) -> str:
    if failure or validity.state == "invalid":
        return "failed"
    if explicit:
        return explicit
    if validity.state == "unknown" or raw.get("readability") == "blurry":
        return "unknown"
    if kind in {"detection", "tracking", "retrieval", "human", "tool_output"}:
        return "not_applicable"
    return "succeeded"


def adapt_observation(
    result: Any,
    *,
    observation_type: ObservationKind,
    observation_id: str,
    investigation_id: str,
    tenant_id: str,
    user_id: str,
    source_id: str,
    window: Window | Mapping[str, Any],
    timestamps: Sequence[Any] | None = None,
    method: MethodRef | Mapping[str, Any] | str | None = None,
    tool_invocation_id: str | None = None,
    roi: ROI | Mapping[str, Any] | None = None,
    modality: Literal["visual", "audio", "ocr", "asr", "metadata"] | None = None,
    source_frames: Sequence[SourceFrameLocator | Mapping[str, Any] | None] | None = None,
    raw_artifact_refs: Sequence[ArtifactRef | Mapping[str, Any]] | None = None,
    content_hash: str = "",
    payload_fields: Mapping[str, Any] | None = None,
    summary: Reason | Mapping[str, Any] | None = None,
    quotes: Sequence[ModelQuote | Mapping[str, Any]] | None = None,
    acquisition: Acquisition | Mapping[str, Any] | None = None,
    validity: ObservationValidity | Mapping[str, Any] | str | None = None,
    semantic_status: str | None = None,
    created_at: datetime | str | None = None,
    supersedes: Sequence[str] | None = None,
) -> Observation:
    """Normalize one provider result without losing provenance or validity."""
    raw = _raw_dict(result)
    window_obj = window if isinstance(window, Window) else Window.model_validate(window)
    default_modality = {
        "visual": "visual", "detection": "visual", "tracking": "visual", "tool_output": "visual",
        "ocr": "ocr", "asr": "audio", "retrieval": "metadata", "human": "metadata",
    }[observation_type]
    roi_obj = roi or raw.get("roi") or {"kind": "full_frame", "coordinate_space": "not_applicable"}
    validity_obj, failure = _validity(raw, validity)
    fields = dict(raw)
    fields.update(dict(payload_fields or {}))
    artifact_values = raw_artifact_refs
    if artifact_values is None:
        artifact_values = raw.get("raw_artifact_refs", raw.get("artifacts", ()))
    artifacts = [
        item if isinstance(item, ArtifactRef) else ArtifactRef.model_validate(item)
        for item in artifact_values
    ]
    quote_values = raw.get("quotes", []) if quotes is None else quotes
    acquired = acquisition if acquisition is not None else raw.get("acquisition")
    return Observation(
        observation_id=observation_id,
        investigation_id=investigation_id,
        tenant_id=tenant_id,
        user_id=user_id,
        observation_type=observation_type,
        tool_invocation_id=tool_invocation_id or raw.get("tool_invocation_id"),
        source_id=source_id,
        content_hash=content_hash or hashlib.sha256(_canonical(raw).encode("utf-8")).hexdigest(),
        timebase_id=window_obj.timebase_id,
        window=window_obj,
        timestamps=_instants(observation_id, raw, timestamps, source_frames),
        roi=roi_obj,
        modality=modality or raw.get("modality") or default_modality,
        method=_method_ref(raw, method),
        raw_artifact_refs=artifacts,
        payload=ObservationPayload(
            summary=summary if summary is not None else raw.get("summary"),
            quotes=list(quote_values),
            fields=fields,
            acquisition=acquired,
        ),
        validity=validity_obj,
        semantic_status=_semantic_status(
            observation_type, raw, validity_obj, failure,
            semantic_status if semantic_status is not None else raw.get("semantic_status")
        ),
        created_at=created_at or raw.get("created_at") or datetime.now(timezone.utc),
        supersedes=list(supersedes if supersedes is not None else raw.get("supersedes", [])),
    )


def _typed(kind: ObservationKind, result: Any, **kwargs: Any) -> Observation:
    return adapt_observation(result, observation_type=kind, **kwargs)


def visual_observation(result: Any = None, **kwargs: Any) -> Observation:
    return _typed("visual", result, **kwargs)


def detection_observation(result: Any = None, **kwargs: Any) -> Observation:
    return _typed("detection", result, **kwargs)


def tracking_observation(result: Any = None, **kwargs: Any) -> Observation:
    return _typed("tracking", result, **kwargs)


def ocr_observation(result: Any = None, **kwargs: Any) -> Observation:
    return _typed("ocr", result, **kwargs)


def asr_observation(result: Any = None, **kwargs: Any) -> Observation:
    return _typed("asr", result, **kwargs)


def retrieval_observation(result: Any = None, **kwargs: Any) -> Observation:
    return _typed("retrieval", result, **kwargs)


def human_observation(result: Any = None, **kwargs: Any) -> Observation:
    return _typed("human", result, **kwargs)


def measurement_observation(result: Any = None, **kwargs: Any) -> Observation:
    fields = dict(kwargs.pop("payload_fields", {}) or {})
    fields["output_kind"] = "measurement"
    return _typed("tool_output", result, payload_fields=fields, **kwargs)


_ADAPTERS = {
    "visual": visual_observation,
    "detection": detection_observation,
    "tracking": tracking_observation,
    "measurement": measurement_observation,
    "ocr": ocr_observation,
    "asr": asr_observation,
    "retrieval": retrieval_observation,
    "human": human_observation,
}


def adapt_tool_result(kind: str, result: Any = None, **kwargs: Any) -> Observation:
    """Dispatch by capability kind; unknown kinds fail rather than losing their type."""
    try:
        adapter = _ADAPTERS[kind]
    except KeyError:
        raise ValueError(f"unsupported_observation_kind:{kind}") from None
    return adapter(result, **kwargs)


observation_from_tool_result = adapt_tool_result


@dataclass(frozen=True)
class MeasurementEvidence:
    """The immutable provider Observation plus its typed, entity-bound Measurement."""

    observation: Observation
    measurement: Measurement


def adapt_measurement_result(
    result: Any,
    *,
    measurement_id: str,
    question_id: str,
    targets: Sequence[MeasurementTarget | Mapping[str, Any]],
    quantity: str | None = None,
    revision: int = 1,
    as_of: datetime | str | None = None,
    supersedes: Sequence[str] = (),
    **context: Any,
) -> MeasurementEvidence:
    raw = _raw_dict(result)
    observation = measurement_observation(raw, **context)
    metric = str(quantity or raw.get("metric") or raw.get("quantity") or "other")
    metric = {"dwell": "duration"}.get(metric, metric)
    unit = str(raw.get("unit") or "unknown")
    raw_values = raw.get("values")
    if isinstance(raw_values, Sequence) and not isinstance(raw_values, (str, bytes)):
        values = list(raw_values)
    elif raw.get("value") is not None:
        values = [{
            "name": str(raw.get("metric") or metric),
            "value": raw["value"],
            "unit": unit,
            "t_start": observation.window.t_start,
            "t_end": observation.window.t_end,
        }]
    else:
        values = []
    limitations = [
        item if isinstance(item, Mapping) else {"provider_note": str(item)}
        for item in raw.get("limitations", [])
    ]
    measurement = Measurement(
        measurement_id=measurement_id,
        observation_id=observation.observation_id,
        question_id=question_id,
        targets=list(targets),
        quantity=metric,
        values=values,
        unit=unit,
        method=observation.method,
        window=observation.window,
        validity=observation.validity.state,
        invalid_reason_code=observation.validity.reason_code,
        limitations=limitations,
        calibration_ref=raw.get("calibration_ref"),
        evidence_ids=[observation.observation_id],
        revision=revision,
        as_of=as_of or observation.created_at,
        supersedes=list(supersedes),
    )
    return MeasurementEvidence(observation=observation, measurement=measurement)


adapt_measurement = adapt_measurement_result


def measurement_from_result(result: Any, **kwargs: Any) -> Measurement:
    return adapt_measurement_result(result, **kwargs).measurement


__all__ = [
    "MeasurementEvidence",
    "ObservationKind",
    "adapt_measurement",
    "adapt_measurement_result",
    "adapt_observation",
    "adapt_tool_result",
    "asr_observation",
    "detection_observation",
    "human_observation",
    "measurement_from_result",
    "measurement_observation",
    "observation_from_tool_result",
    "ocr_observation",
    "retrieval_observation",
    "tracking_observation",
    "visual_observation",
]
