"""bmc-e6-ha 适配器端到端：通道去重、设备隔离与派生评分不覆写观察。

全部为合成实体与合成数值（见 tests/fixtures/synthetic/README.md）。
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from custom_components.openhealthrouter.converters import (
    REASON_NATIVE_ID_MISSING,
    REASON_RECORD_EMPTY,
)

AHI_ENTITY = "sensor.synthetic_bmc_e6_ahi"
SCORE_ENTITY = "sensor.synthetic_bmc_e6_score"
DURATION_ENTITY = "sensor.synthetic_bmc_e6_duration"
DEVICE_B_ENTITY = "sensor.synthetic_bmc_e6_device_b_ahi"
RECORD_NO = "synthetic-record-0001"
RECORD_DATE = "2026-11-11"


def _mapping(
    entity: str,
    metric: str,
    unit: str,
    device_ref: str = "device_local_1",
    **overrides: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "mapping_id": f"{entity}::{metric}",
        "source_entity": entity,
        "subject_ref": "subject_local_1",
        "metric": metric,
        "unit": unit,
        "adapter": "bmc-e6-ha",
        "device_ref": device_ref,
        "provenance_type": "observation",
        "quality_issues": [],
        "enabled": True,
    }
    payload.update(overrides)
    return payload


def _set(
    set_state: Any,
    entity: str,
    value: str,
    unit: str,
    channel: str,
    **overrides: Any,
) -> None:
    attributes: dict[str, Any] = {
        "unit_of_measurement": unit,
        "record_no": RECORD_NO,
        "record_date": RECORD_DATE,
        "source": channel,
    }
    attributes.update(overrides)
    set_state(entity_id=entity, value=value, force_update=True, **attributes)


async def test_channels_collapse_to_one_stored_event(
    hass: HomeAssistant,
    setup_entry: Any,
    set_state: Any,
    read_events: Any,
) -> None:
    entry = await setup_entry(
        [_mapping(AHI_ENTITY, "sleep.apnea_hypopnea_index", "events/h")]
    )

    _set(set_state, AHI_ENTITY, "6.4", "events/h", "ble")
    await hass.async_block_till_done()
    _set(set_state, AHI_ENTITY, "6.6", "events/h", "cloud")
    await hass.async_block_till_done()
    _set(set_state, AHI_ENTITY, "6.5", "events/h", "mini_ble")
    await hass.async_block_till_done()

    events = read_events(entry)
    assert len(events) == 1
    assert entry.runtime_data.state.ingested_total == 1
    assert entry.runtime_data.state.duplicates_total == 2
    assert events[0].source.native_id == RECORD_NO
    assert events[0].context["channel"] == "ble"


async def test_same_record_no_on_two_devices_keeps_two_events(
    hass: HomeAssistant,
    setup_entry: Any,
    set_state: Any,
    read_events: Any,
) -> None:
    entry = await setup_entry(
        [
            _mapping(AHI_ENTITY, "sleep.apnea_hypopnea_index", "events/h"),
            _mapping(
                DEVICE_B_ENTITY,
                "sleep.apnea_hypopnea_index",
                "events/h",
                device_ref="device_local_2",
            ),
        ]
    )

    _set(set_state, AHI_ENTITY, "6.4", "events/h", "ble")
    await hass.async_block_till_done()
    _set(set_state, DEVICE_B_ENTITY, "6.4", "events/h", "cloud")
    await hass.async_block_till_done()

    events = read_events(entry)
    assert len(events) == 2
    assert len({event.event_id for event in events}) == 2
    assert {event.device_ref for event in events} == {
        "device_local_1",
        "device_local_2",
    }
    assert entry.runtime_data.state.duplicates_total == 0


async def test_vendor_score_does_not_replace_observation(
    hass: HomeAssistant,
    setup_entry: Any,
    set_state: Any,
    read_events: Any,
) -> None:
    entry = await setup_entry(
        [
            _mapping(AHI_ENTITY, "sleep.apnea_hypopnea_index", "events/h"),
            _mapping(
                SCORE_ENTITY,
                "sleep.therapy_score",
                "score",
                provenance_type="derived.vendor",
                quality_issues=["estimated"],
            ),
        ]
    )

    _set(set_state, AHI_ENTITY, "6.4", "events/h", "ble")
    await hass.async_block_till_done()
    _set(set_state, SCORE_ENTITY, "92", "score", "cloud")
    await hass.async_block_till_done()

    events = {event.metric: event for event in read_events(entry)}
    assert set(events) == {"sleep.apnea_hypopnea_index", "sleep.therapy_score"}
    observation = events["sleep.apnea_hypopnea_index"]
    derived = events["sleep.therapy_score"]
    assert observation.provenance.type == "observation"
    assert derived.provenance.type == "derived.vendor"
    assert "estimated" in derived.quality.issues
    assert observation.value == 6.4


async def test_score_without_record_no_dedupes_by_report_day(
    hass: HomeAssistant,
    setup_entry: Any,
    set_state: Any,
    read_events: Any,
) -> None:
    """评分没有 record_no：同一天重复上报只入库一条，不同日各自一条，不覆盖观察。"""
    entry = await setup_entry(
        [
            _mapping(AHI_ENTITY, "sleep.apnea_hypopnea_index", "events/h"),
            _mapping(
                SCORE_ENTITY,
                "sleep.therapy_score",
                "score",
                provenance_type="derived.vendor",
                quality_issues=["estimated"],
            ),
        ]
    )

    _set(set_state, SCORE_ENTITY, "90", "score", "day", record_no=None)
    await hass.async_block_till_done()
    _set(set_state, SCORE_ENTITY, "95", "score", "day", record_no=None)
    await hass.async_block_till_done()
    _set(
        set_state,
        SCORE_ENTITY,
        "91",
        "score",
        "card",
        record_no=None,
        record_date="2026-11-12",
    )
    await hass.async_block_till_done()
    _set(set_state, AHI_ENTITY, "6.4", "events/h", "ble")
    await hass.async_block_till_done()

    events = read_events(entry)
    scores = {
        event.source.native_id: event
        for event in events
        if event.metric == "sleep.therapy_score"
    }
    assert set(scores) == {"day:2026-11-11", "day:2026-11-12"}
    observation = next(
        event for event in events if event.metric == "sleep.apnea_hypopnea_index"
    )
    assert observation.source.native_id == RECORD_NO
    assert all(event.event_id != observation.event_id for event in scores.values())
    assert entry.runtime_data.state.duplicates_total == 1


async def test_empty_placeholder_record_is_not_stored(
    hass: HomeAssistant,
    setup_entry: Any,
    set_state: Any,
    read_events: Any,
) -> None:
    entry = await setup_entry(
        [_mapping(DURATION_ENTITY, "sleep.therapy_duration", "h")]
    )

    _set(set_state, DURATION_ENTITY, "0", "h", "ble")

    assert read_events(entry) == []
    assert entry.runtime_data.state.last_skip_reason == REASON_RECORD_EMPTY


async def test_therapy_ble_then_cloud_with_day_score_keeps_one_each(
    hass: HomeAssistant,
    setup_entry: Any,
    set_state: Any,
    read_events: Any,
) -> None:
    """更接近现网：治疗 ble→cloud 同 record_no，评分 source=day，各一条。"""
    entry = await setup_entry(
        [
            _mapping(AHI_ENTITY, "sleep.apnea_hypopnea_index", "events/h"),
            _mapping(
                SCORE_ENTITY,
                "sleep.therapy_score",
                "score",
                provenance_type="derived.vendor",
                quality_issues=["estimated"],
            ),
        ]
    )

    _set(set_state, AHI_ENTITY, "6.4", "events/h", "ble")
    await hass.async_block_till_done()
    _set(set_state, AHI_ENTITY, "6.5", "events/h", "cloud")
    await hass.async_block_till_done()
    _set(
        set_state,
        SCORE_ENTITY,
        "92",
        "score",
        "day",
        record_no="synthetic-record-0001",
        report_key="day:2026-11-11",
    )
    await hass.async_block_till_done()

    events = read_events(entry)
    by_metric = {event.metric: event for event in events}
    assert len(events) == 2
    assert entry.runtime_data.state.duplicates_total == 1
    therapy = by_metric["sleep.apnea_hypopnea_index"]
    score = by_metric["sleep.therapy_score"]
    assert therapy.source.native_id == RECORD_NO
    assert score.source.native_id == "day:2026-11-11"
    assert therapy.context["channel"] == "ble"
    assert score.context["channel"] == "day"


async def test_missing_record_no_is_skipped_not_hashed(
    hass: HomeAssistant,
    setup_entry: Any,
    set_state: Any,
    read_events: Any,
) -> None:
    entry = await setup_entry(
        [_mapping(AHI_ENTITY, "sleep.apnea_hypopnea_index", "events/h")]
    )

    _set(set_state, AHI_ENTITY, "6.4", "events/h", "ble", record_no=None)
    await hass.async_block_till_done()
    _set(set_state, AHI_ENTITY, "6.9", "events/h", "cloud", record_no=None)
    await hass.async_block_till_done()

    assert read_events(entry) == []
    assert entry.runtime_data.state.last_skip_reason == REASON_NATIVE_ID_MISSING
