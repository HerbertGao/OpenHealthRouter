"""bmc-e6-ha 适配器：身份、日期精度、派生标记与跳过规则。

全部为合成实体与合成数值（见 tests/fixtures/synthetic/README.md）。
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.openhealthrouter.bmc_e6_ha import (
    ATTRIBUTE_RECORD_DATE,
    ATTRIBUTE_RECORD_NO,
    ATTRIBUTE_SOURCE,
    INTEGRATION,
    BmcE6HaConverter,
)
from custom_components.openhealthrouter.converters import (
    CONVERTER_BMC_E6_HA,
    KIND_HA_ENTITY,
    REASON_NATIVE_ID_MISSING,
    REASON_RECORD_EMPTY,
    ConversionSkip,
)
from custom_components.openhealthrouter.mapping import (
    REASON_TIME_NOT_PARSEABLE,
    REASON_TIME_UNAVAILABLE,
    EntityMapping,
    StateView,
)
from custom_components.openhealthrouter.models import HealthEvent

SH = ZoneInfo("Asia/Shanghai")
ENTITY = "sensor.synthetic_bmc_e6_ahi"
TEST_INTEGRATION = "synthetic_bmc_e6_ha"


def _mapping(**overrides: Any) -> EntityMapping:
    payload: dict[str, Any] = {
        "mapping_id": f"{ENTITY}::sleep.apnea_hypopnea_index",
        "source_entity": ENTITY,
        "subject_ref": "subject_local_1",
        "metric": "sleep.apnea_hypopnea_index",
        "unit": "events/h",
        "adapter": "bmc-e6-ha",
        "device_ref": "device_local_1",
        "provenance_type": "observation",
    }
    payload.update(overrides)
    return EntityMapping.model_validate(payload)


def _view(state: str = "6.4", **attributes: Any) -> StateView:
    merged: dict[str, Any] = {
        "unit_of_measurement": "events/h",
        ATTRIBUTE_RECORD_NO: "synthetic-record-0001",
        ATTRIBUTE_RECORD_DATE: "2026-11-11",
        ATTRIBUTE_SOURCE: "ble",
    }
    merged.update(attributes)
    return StateView(
        entity_id=ENTITY,
        state=state,
        attributes=merged,
        last_changed=datetime(2026, 11, 12, 9, 0, 1, tzinfo=SH),
        timezone_name="Asia/Shanghai",
        integration=TEST_INTEGRATION,
    )


def _event(mapping: EntityMapping, view: StateView) -> HealthEvent:
    result = BmcE6HaConverter(mapping, view, TEST_INTEGRATION).convert()
    assert not isinstance(result, ConversionSkip), result
    return result


def _skip(mapping: EntityMapping, view: StateView) -> str:
    result = BmcE6HaConverter(mapping, view, TEST_INTEGRATION).convert()
    assert isinstance(result, ConversionSkip), result
    return result.reason


def test_same_record_no_across_channels_keeps_one_identity() -> None:
    """同设备、同 record_no、同指标：通道、值、到达时间都不参与身份。"""
    ble = _event(_mapping(), _view("6.4", **{ATTRIBUTE_SOURCE: "ble"}))
    cloud = _event(_mapping(), _view("6.6", **{ATTRIBUTE_SOURCE: "cloud"}))
    mini = _event(_mapping(), _view("6.5", **{ATTRIBUTE_SOURCE: "mini_ble"}))

    assert ble.event_id == cloud.event_id == mini.event_id
    assert ble.source.native_id == "synthetic-record-0001"
    assert ble.source.integration == TEST_INTEGRATION
    assert ble.context["channel"] == "ble"
    assert cloud.context["channel"] == "cloud"
    assert mini.context["channel"] == "mini_ble"


def test_same_record_no_on_two_devices_is_not_merged() -> None:
    first = _event(_mapping(device_ref="device_local_1"), _view())
    second = _event(_mapping(device_ref="device_local_2"), _view())

    assert first.event_id != second.event_id
    assert first.source.native_id == second.source.native_id


def test_record_date_only_stays_day_precision() -> None:
    event = _event(_mapping(), _view())

    assert event.observed_at.precision == "day"
    assert event.observed_at.start == date(2026, 11, 11)
    assert not isinstance(event.observed_at.start, datetime)


def test_noon_encoded_record_date_is_not_a_fabricated_moment() -> None:
    """空边界记录常把日期编码成 T12:00:00：适配器只取报告日。"""
    event = _event(_mapping(), _view(**{ATTRIBUTE_RECORD_DATE: "2026-11-11T12:00:00"}))

    assert event.observed_at.precision == "day"
    assert event.observed_at.start == date(2026, 11, 11)


def test_vendor_score_is_derived_and_observation_stays_observation() -> None:
    score = _event(
        _mapping(
            mapping_id=f"{ENTITY}::sleep.therapy_score",
            metric="sleep.therapy_score",
            unit="score",
            provenance_type="derived.vendor",
            quality_issues=["estimated"],
        ),
        _view("92", unit_of_measurement="score"),
    )
    ahi = _event(_mapping(), _view())

    assert score.provenance.type == "derived.vendor"
    assert "estimated" in score.quality.issues
    assert ahi.provenance.type == "observation"
    assert "estimated" not in ahi.quality.issues
    assert score.event_id != ahi.event_id


def test_duration_minutes_are_converted_per_contract() -> None:
    event = _event(
        _mapping(
            mapping_id=f"{ENTITY}::sleep.therapy_duration",
            metric="sleep.therapy_duration",
            unit="min",
        ),
        _view("437", unit_of_measurement="min"),
    )

    assert event.unit == "h"
    assert event.value == pytest.approx(7.2833, abs=1e-4)
    assert "unit_converted" in event.quality.issues
    assert event.observed_at.precision == "day"


@pytest.mark.parametrize("state", ["0", "0.0"])
def test_zero_therapy_duration_is_skipped_as_empty_placeholder(state: str) -> None:
    """治疗时长为 0 才视为无治疗数据（日期边界或次日占位记录）。"""
    mapping = _mapping(
        mapping_id=f"{ENTITY}::sleep.therapy_duration",
        metric="sleep.therapy_duration",
        unit="h",
    )
    view = _view(state, unit_of_measurement="h")

    assert _skip(mapping, view) == REASON_RECORD_EMPTY


def test_zero_ahi_night_is_kept() -> None:
    """真实的 0 AHI 夜晚必须入库，不能和空占位记录混为一谈。"""
    event = _event(_mapping(), _view("0"))

    assert event.metric == "sleep.apnea_hypopnea_index"
    assert event.value == 0
    assert event.observed_at.precision == "day"


def test_zero_ahi_with_zero_treat_time_is_skipped() -> None:
    """属性里带了 treatTime=0 时，任何指标都按空占位记录跳过。"""
    assert _skip(_mapping(), _view("0", treatTime=0)) == REASON_RECORD_EMPTY


@pytest.mark.parametrize("value", [None, "", "  "])
def test_missing_record_no_is_skipped_not_hashed(value: Any) -> None:
    """缺原生 ID 时不能退回内容散列：那会把同一记录算成两个事件。"""
    assert _skip(_mapping(), _view(**{ATTRIBUTE_RECORD_NO: value})) == (
        REASON_NATIVE_ID_MISSING
    )

    without_native_id = replace(
        _view(),
        attributes={
            key: item
            for key, item in _view().attributes.items()
            if key != ATTRIBUTE_RECORD_NO
        },
    )
    assert _skip(_mapping(), without_native_id) == REASON_NATIVE_ID_MISSING


@pytest.mark.parametrize("value", [None, ""])
def test_missing_record_date_is_skipped_without_fallback(value: Any) -> None:
    mapping = _mapping(fallback_time="state.last_changed")

    assert _skip(mapping, _view(**{ATTRIBUTE_RECORD_DATE: value})) == (
        REASON_TIME_UNAVAILABLE
    )


def test_unparseable_record_date_has_its_own_reason() -> None:
    assert _skip(_mapping(), _view(**{ATTRIBUTE_RECORD_DATE: "not-a-date"})) == (
        REASON_TIME_NOT_PARSEABLE
    )


def test_adapter_is_identifiable_in_the_event() -> None:
    event = _event(_mapping(), _view())

    assert BmcE6HaConverter.kind == KIND_HA_ENTITY
    assert event.source.kind == "ha_entity"
    assert event.provenance.converter == CONVERTER_BMC_E6_HA
    assert event.source.integration == TEST_INTEGRATION
    assert event.evidence.raw_attributes[ATTRIBUTE_RECORD_NO] == "synthetic-record-0001"
    assert event.evidence.raw_attributes[ATTRIBUTE_SOURCE] == "ble"


def test_default_integration_is_channel_independent() -> None:
    event = BmcE6HaConverter(_mapping(), _view()).convert()

    assert isinstance(event, HealthEvent)
    assert event.source.integration == INTEGRATION == "bmc-e6-ha"
