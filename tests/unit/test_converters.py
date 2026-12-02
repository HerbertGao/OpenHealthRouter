"""转换协议：HA 适配器委托与已规范化事件转换。"""

from __future__ import annotations

import copy
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.openhealthrouter.converters import (
    CONVERSION_REASONS,
    KIND_FHIR_BUNDLE,
    KIND_HA_ENTITY,
    KIND_MANUAL_SERVICE,
    KIND_WEBHOOK_BATCH,
    ConversionSkip,
    ConverterUnavailable,
    HaEntityConverter,
    NormalizedEventConverter,
    WebhookBatchConverter,
    converter_for,
)
from custom_components.openhealthrouter.mapping import (
    REASON_STATE_UNKNOWN,
    EntityMapping,
    StateView,
    map_state_to_event,
)
from custom_components.openhealthrouter.models import HealthEvent

SH = ZoneInfo("Asia/Shanghai")

BASE_EVENT: dict[str, Any] = {
    "schemaVersion": "1.0",
    "subjectRef": "subject_local_1",
    "metric": "body.weight",
    "value": 72.4,
    "unit": "kg",
    "observedAt": {
        "start": "2026-01-01T00:00:00+08:00",
        "precision": "second",
        "timezone": "Asia/Shanghai",
    },
    "recordedAt": "2026-01-01T00:00:01+08:00",
    "source": {
        "kind": "ha_entity",
        "entityId": "sensor.synthetic_scale_weight",
        "integration": "synthetic_scale",
    },
    "provenance": {"type": "observation"},
}


def _mapping() -> EntityMapping:
    return EntityMapping(
        mapping_id="sensor.synthetic_scale_weight::body.weight",
        source_entity="sensor.synthetic_scale_weight",
        subject_ref="subject_local_1",
        metric="body.weight",
        unit="kg",
        observed_at_attribute="measured_at",
    )


def _view(state: str = "72.4") -> StateView:
    return StateView(
        entity_id="sensor.synthetic_scale_weight",
        state=state,
        attributes={
            "unit_of_measurement": "kg",
            "measured_at": "2026-11-12T08:00:00+08:00",
        },
        last_changed=datetime(2026, 11, 12, 8, 0, 1, tzinfo=SH),
        timezone_name="Asia/Shanghai",
        integration="synthetic_scale",
    )


def test_ha_converter_delegates_to_mapping() -> None:
    mapping, view = _mapping(), _view()
    converted = HaEntityConverter(mapping, view).convert()
    assert isinstance(converted, HealthEvent)
    # recordedAt 每次取当前时间，只比较身份与内容确定性部分
    direct = map_state_to_event(mapping, view)
    assert isinstance(direct, HealthEvent)
    assert converted.event_id == direct.event_id
    skipped = HaEntityConverter(mapping, _view("unknown")).convert()
    assert skipped == ConversionSkip(REASON_STATE_UNKNOWN)


def test_normalized_converter_accepts_health_event_json() -> None:
    event = NormalizedEventConverter(copy.deepcopy(BASE_EVENT)).convert()
    assert isinstance(event, HealthEvent)
    assert event.event_id is not None


def test_normalized_converter_rejects_invalid_and_non_object() -> None:
    bad = copy.deepcopy(BASE_EVENT)
    bad["value"] = "seventy"
    assert NormalizedEventConverter(bad).convert() == ConversionSkip("event_invalid")
    assert NormalizedEventConverter(
        ["not", "an", "object"]
    ).convert() == ConversionSkip("record_not_object")


def test_converter_for_kinds() -> None:
    manual = converter_for(KIND_MANUAL_SERVICE, BASE_EVENT)
    batch = converter_for(KIND_WEBHOOK_BATCH, BASE_EVENT)
    assert isinstance(manual, NormalizedEventConverter)
    assert isinstance(batch, WebhookBatchConverter)
    assert manual.kind == KIND_MANUAL_SERVICE
    for kind in (KIND_FHIR_BUNDLE, KIND_HA_ENTITY, "unknown"):
        with pytest.raises(ConverterUnavailable):
            converter_for(kind, BASE_EVENT)


def test_conversion_reasons_are_closed() -> None:
    assert {
        "record_not_object",
        "event_invalid",
        "native_id_missing",
        "record_empty",
    } == CONVERSION_REASONS
    with pytest.raises(ValueError):
        ConversionSkip("value_was_72.4")
