"""bmc-e6-ha 适配器：身份、日期精度、派生标记与跳过规则。

全部为合成实体与合成数值（见 tests/fixtures/synthetic/README.md）。
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.openhealthrouter.bmc_e6_ha import (
    ATTRIBUTE_RECORD_DATE,
    ATTRIBUTE_RECORD_NO,
    ATTRIBUTE_REPORT_KEY,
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


SCORE_ENTITY = "sensor.synthetic_bmc_e6_score"
SCORE_TITLE = "synthetic-title"
SCORE_SUMMARY = "synthetic-summary"
DAY_KEY = "day:2026-11-11"


def _score_mapping(**overrides: Any) -> EntityMapping:
    payload: dict[str, Any] = {
        "mapping_id": f"{SCORE_ENTITY}::sleep.therapy_score",
        "source_entity": SCORE_ENTITY,
        "metric": "sleep.therapy_score",
        "unit": "score",
        "device_ref": "device_local_1",
        "provenance_type": "derived.vendor",
        "quality_issues": ["estimated"],
    }
    payload.update(overrides)
    return _mapping(**payload)


def _score_view(state: str = "92", **attributes: Any) -> StateView:
    merged: dict[str, Any] = {
        "unit_of_measurement": "score",
        ATTRIBUTE_RECORD_DATE: "2026-11-11",
        ATTRIBUTE_SOURCE: "day",
        "score_title": SCORE_TITLE,
        "score_summary": SCORE_SUMMARY,
    }
    merged.update(attributes)
    return StateView(
        entity_id=SCORE_ENTITY,
        state=state,
        attributes=merged,
        last_changed=datetime(2026, 11, 12, 9, 0, 1, tzinfo=SH),
        timezone_name="Asia/Shanghai",
        integration=TEST_INTEGRATION,
    )


def test_score_without_record_no_uses_report_day_key() -> None:
    """云端评分没有 record_no：用报告日键，事件仍是日精度、派生且带日期通道。"""
    event = _event(_score_mapping(), _score_view())

    assert event.source.native_id == DAY_KEY
    assert event.observed_at.precision == "day"
    assert event.observed_at.start == date(2026, 11, 11)
    assert event.context["channel"] == "day"
    assert event.provenance.type == "derived.vendor"
    assert "estimated" in event.quality.issues
    assert ATTRIBUTE_RECORD_NO not in event.evidence.raw_attributes
    assert event.evidence.raw_attributes[ATTRIBUTE_RECORD_DATE] == "2026-11-11"
    assert event.evidence.raw_attributes[ATTRIBUTE_SOURCE] == "day"


def test_score_day_key_collapses_channels_on_same_day() -> None:
    day = _event(_score_mapping(), _score_view("90", **{ATTRIBUTE_SOURCE: "day"}))
    card = _event(_score_mapping(), _score_view("95", **{ATTRIBUTE_SOURCE: "card"}))

    assert day.event_id == card.event_id
    assert day.context["channel"] == "day"
    assert card.context["channel"] == "card"


def test_score_day_key_keeps_different_days_apart() -> None:
    first = _event(_score_mapping(), _score_view())
    second = _event(
        _score_mapping(), _score_view(**{ATTRIBUTE_RECORD_DATE: "2026-11-12"})
    )

    assert first.event_id != second.event_id
    assert second.source.native_id == "day:2026-11-12"


def test_score_same_day_with_different_values_shares_identity() -> None:
    lower = _event(_score_mapping(), _score_view("90"))
    higher = _event(_score_mapping(), _score_view("95"))

    assert lower.event_id == higher.event_id


def test_score_noon_encoded_record_date_yields_same_day_key() -> None:
    noon = _event(
        _score_mapping(), _score_view(**{ATTRIBUTE_RECORD_DATE: "2026-11-11T12:00:00"})
    )
    plain = _event(_score_mapping(), _score_view())

    assert noon.source.native_id == DAY_KEY
    assert noon.event_id == plain.event_id


def test_score_record_no_is_evidence_not_native_id() -> None:
    """现网评分同时有 record_no：身份仍走日键，record_no 只进证据。"""
    event = _event(
        _score_mapping(),
        _score_view(**{ATTRIBUTE_RECORD_NO: "synthetic-record-0001"}),
    )

    assert event.source.native_id == DAY_KEY
    assert event.evidence.raw_attributes[ATTRIBUTE_RECORD_NO] == (
        "synthetic-record-0001"
    )


def test_score_production_and_historical_shapes_share_event_id() -> None:
    """部署前仅 record_date 自拼日键，与现网 record_no + report_key 同日同 eventId。"""
    historical = _event(_score_mapping(), _score_view())
    production = _event(
        _score_mapping(),
        _score_view(
            **{
                ATTRIBUTE_RECORD_NO: "synthetic-record-0001",
                ATTRIBUTE_REPORT_KEY: DAY_KEY,
            }
        ),
    )

    assert historical.source.native_id == DAY_KEY
    assert production.source.native_id == DAY_KEY
    assert historical.event_id == production.event_id
    assert production.evidence.raw_attributes[ATTRIBUTE_RECORD_NO] == (
        "synthetic-record-0001"
    )
    assert ATTRIBUTE_RECORD_NO not in historical.evidence.raw_attributes


def test_score_uses_report_key_when_present() -> None:
    """上游补上 report_key 后，同日评分的 eventId 与自拼日键完全一致。"""
    with_key = _event(
        _score_mapping(), _score_view(**{ATTRIBUTE_REPORT_KEY: " day:2026-11-11 "})
    )
    derived = _event(_score_mapping(), _score_view())

    assert with_key.source.native_id == DAY_KEY
    assert with_key.event_id == derived.event_id
    assert with_key.evidence.raw_attributes[ATTRIBUTE_REPORT_KEY] == DAY_KEY
    assert ATTRIBUTE_RECORD_NO not in with_key.evidence.raw_attributes


def test_score_report_key_wins_over_conflicting_record_date() -> None:
    """report_key 与 record_date 不一致时不静默纠正：身份以 report_key 为准。"""
    event = _event(
        _score_mapping(),
        _score_view(
            **{
                ATTRIBUTE_REPORT_KEY: "day:2026-11-10",
                ATTRIBUTE_RECORD_DATE: "2026-11-11",
            }
        ),
    )

    assert event.source.native_id == "day:2026-11-10"
    assert event.observed_at.start == date(2026, 11, 11)


@pytest.mark.parametrize(
    "value",
    [None, "", "  ", 20261111, "card", "day:", "day:not-a-date", "day:2026-02-30"],
)
def test_score_falls_back_to_derived_key_when_report_key_is_unusable(
    value: Any,
) -> None:
    event = _event(_score_mapping(), _score_view(**{ATTRIBUTE_REPORT_KEY: value}))

    assert event.source.native_id == DAY_KEY
    assert ATTRIBUTE_REPORT_KEY not in event.evidence.raw_attributes


def test_score_card_report_key_is_ignored_in_favor_of_record_date() -> None:
    """旧版/卡片兜底给固定值 card：不是日键，用 record_date 自拼。"""
    event = _event(_score_mapping(), _score_view(**{ATTRIBUTE_REPORT_KEY: "card"}))

    assert event.source.native_id == DAY_KEY
    assert ATTRIBUTE_REPORT_KEY not in event.evidence.raw_attributes


def test_score_card_report_key_without_record_date_is_skipped() -> None:
    attributes: dict[str, Any] = {
        ATTRIBUTE_REPORT_KEY: "card",
        ATTRIBUTE_RECORD_DATE: None,
    }
    assert _skip(_score_mapping(), _score_view(**attributes)) == (
        REASON_TIME_UNAVAILABLE
    )


def test_score_invalid_day_key_is_ignored() -> None:
    """`day:` 后面的日期不合法时，不能拿它当身份。"""
    event = _event(
        _score_mapping(), _score_view(**{ATTRIBUTE_REPORT_KEY: "day:not-a-date"})
    )

    assert event.source.native_id == DAY_KEY


def test_score_report_key_basic_iso_format_matches_derived_key() -> None:
    """基本格式也归一到 `day:YYYY-MM-DD`，与自拼值同身份。"""
    event = _event(
        _score_mapping(), _score_view(**{ATTRIBUTE_REPORT_KEY: "day:20261111"})
    )

    assert event.source.native_id == DAY_KEY


def test_score_with_report_key_but_no_record_date_is_skipped() -> None:
    """观察日必须来自 record_date；report_key 不能替代报告日。"""
    attributes: dict[str, Any] = {
        ATTRIBUTE_REPORT_KEY: DAY_KEY,
        ATTRIBUTE_RECORD_DATE: None,
    }
    assert _skip(_score_mapping(), _score_view(**attributes)) == (
        REASON_TIME_UNAVAILABLE
    )


def test_unavailable_shape_score_is_skipped() -> None:
    """unavailable 时只剩 friendly_name/icon：没有报告日，跳过。"""
    view = StateView(
        entity_id=SCORE_ENTITY,
        state="unavailable",
        attributes={"friendly_name": "synthetic-score", "icon": "mdi:sleep"},
        last_changed=datetime(2026, 11, 12, 9, 0, 1, tzinfo=SH),
        timezone_name="Asia/Shanghai",
        integration=TEST_INTEGRATION,
    )

    assert _skip(_score_mapping(), view) == REASON_TIME_UNAVAILABLE


def test_non_score_without_record_no_does_not_read_report_key() -> None:
    attributes: dict[str, Any] = {
        ATTRIBUTE_RECORD_NO: None,
        ATTRIBUTE_REPORT_KEY: DAY_KEY,
    }
    view = _view(**attributes)

    assert _skip(_mapping(), view) == REASON_NATIVE_ID_MISSING


def test_score_with_zero_run_time_is_empty() -> None:
    assert _skip(_score_mapping(), _score_view(runTime=0)) == REASON_RECORD_EMPTY


def test_score_with_positive_run_time_is_kept() -> None:
    event = _event(_score_mapping(), _score_view(runTime=25320))

    assert event.metric == "sleep.therapy_score"


def test_newest_record_fields_do_not_override_current_identity() -> None:
    """newest_* 只表示设备最新记录，不替代当前 record_no / record_date。"""
    event = _event(
        _mapping(),
        _view(
            treatTime=28800,
            newest_record_no="synthetic-record-0099",
            newest_record_date="2026-11-12",
        ),
    )

    assert event.source.native_id == "synthetic-record-0001"
    assert event.observed_at.start == date(2026, 11, 11)


def test_therapy_empty_placeholder_with_zero_run_time_is_skipped() -> None:
    """当前状态 treatTime/runTime=0 的空占位仍跳过，不因其它属性有值而入库。"""
    mapping = _mapping(
        mapping_id=f"{ENTITY}::sleep.apnea_hypopnea_index",
        metric="sleep.apnea_hypopnea_index",
        unit="events/h",
    )
    assert (
        _skip(
            mapping,
            _view(
                "0",
                **{
                    ATTRIBUTE_RECORD_NO: "synthetic-record-0099",
                    ATTRIBUTE_RECORD_DATE: "2026-11-12",
                    "runTime": 0,
                },
            ),
        )
        == REASON_RECORD_EMPTY
    )


def test_therapy_ble_to_cloud_same_record_no_one_event() -> None:
    """治疗 source ble→cloud、同 record_no；评分 source=day，各仍一条身份。"""
    ble = _event(_mapping(), _view("6.4", **{ATTRIBUTE_SOURCE: "ble"}))
    cloud = _event(_mapping(), _view("6.5", **{ATTRIBUTE_SOURCE: "cloud"}))
    score = _event(
        _score_mapping(),
        _score_view(
            **{
                ATTRIBUTE_RECORD_NO: "synthetic-record-0001",
                ATTRIBUTE_REPORT_KEY: DAY_KEY,
            }
        ),
    )

    assert ble.event_id == cloud.event_id
    assert ble.source.native_id == cloud.source.native_id == "synthetic-record-0001"
    assert score.source.native_id == DAY_KEY
    assert score.event_id != ble.event_id


def test_synthetic_bmc_e6_ha_converter_example_runs() -> None:
    """示例脚本须能完整运行，且评分两种形态同日 eventId 相同。"""
    repo = Path(__file__).resolve().parents[2]
    script = repo / "examples" / "synthetic_bmc_e6_ha_converter.py"
    completed = subprocess.run(
        [sys.executable, str(script)],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    rows = json.loads(completed.stdout)
    scores = [row for row in rows if row.get("metric") == "sleep.therapy_score"]
    assert len(scores) == 2
    assert scores[0]["eventId"] == scores[1]["eventId"]
    assert scores[0]["nativeId"] == scores[1]["nativeId"] == DAY_KEY
