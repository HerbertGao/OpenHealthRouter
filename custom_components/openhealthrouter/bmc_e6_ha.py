"""bmc-e6-ha 专用适配器：读它已经写在实体上的属性，产出日汇总事件。

设计依据：openspec/changes/bmc-e6-ha-adapter/design.md D1–D6。
不重写 bmc-e6-ha 的采集逻辑，只做接收与映射：

- 属性契约由 bmc-e6-ha 决定：`record_no`、`record_date`、`source`（ble / cloud /
  mini_ble）。
- 实体选择仍由映射的 `source_entity` 决定，这里不猜任何实体 ID。
- `record_no` → `source.nativeId`；`record_date` → 观察日（`precision: day`）。
- 通道只进 `context.channel` 与 `evidence.rawAttributes`，绝不进身份字段。
- 缺原生 ID / 缺报告日 / 空占位记录一律跳过，不回退内容散列，也不补虚构时刻。
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from typing import Any, ClassVar

from pydantic import ValidationError

from .converters import (
    CONVERTER_BMC_E6_HA,
    KIND_HA_ENTITY,
    REASON_NATIVE_ID_MISSING,
    REASON_RECORD_EMPTY,
    ConversionSkip,
)
from .mapping import (
    REASON_EVENT_INVALID,
    REASON_TIME_NOT_PARSEABLE,
    REASON_TIME_UNAVAILABLE,
    EntityMapping,
    Skipped,
    StateView,
    map_state_to_event,
)
from .models import HealthEvent

INTEGRATION = "bmc-e6-ha"
"""固定来源集成标识：同一设备跨通道必须相同，因此不随通道或 HA 平台名变化。"""

ATTRIBUTE_RECORD_NO = "record_no"
ATTRIBUTE_RECORD_DATE = "record_date"
ATTRIBUTE_SOURCE = "source"


def _text(value: Any) -> str | None:
    """属性转非空文本；record_no 可能是整数，不能被丢掉。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, int):
        return str(value)
    return None


def _report_day(value: Any) -> date | None:
    """报告日一律归一为纯日期：bmc-e6-ha 的空记录常把日期编码成当天 T12:00:00。"""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip()).date()
    except ValueError:
        return None


class BmcE6HaConverter:
    """HA 实体入站的第二个具体实现：bmc-e6-ha 属性的薄专用层。"""

    kind: ClassVar[str] = KIND_HA_ENTITY

    def __init__(
        self,
        mapping: EntityMapping,
        view: StateView,
        integration: str = INTEGRATION,
    ) -> None:
        self._mapping = mapping
        self._view = view
        self._integration = integration

    def convert(self) -> HealthEvent | ConversionSkip:
        attributes = dict(self._view.attributes)
        record_no = _text(attributes.get(ATTRIBUTE_RECORD_NO))
        if record_no is None:
            # 没有原生记录 ID 时不能用内容散列兜底：那会把同一记录的不同通道算成不同事件
            return ConversionSkip(REASON_NATIVE_ID_MISSING)
        raw_date = attributes.get(ATTRIBUTE_RECORD_DATE)
        if raw_date is None or (isinstance(raw_date, str) and not raw_date.strip()):
            return ConversionSkip(REASON_TIME_UNAVAILABLE)
        report_day = _report_day(raw_date)
        if report_day is None:
            return ConversionSkip(REASON_TIME_NOT_PARSEABLE)

        converted = map_state_to_event(
            self._adapter_mapping(),
            self._adapter_view(attributes, report_day, record_no),
        )
        if isinstance(converted, Skipped):
            return ConversionSkip(converted.reason)
        if _is_empty_record(converted, attributes):
            return ConversionSkip(REASON_RECORD_EMPTY)
        return self._annotate(converted, attributes, record_no, report_day)

    def _adapter_mapping(self) -> EntityMapping:
        """属性契约属于适配器：映射里配置的原生 ID / 观察时间属性不参与。"""
        return self._mapping.model_copy(
            update={
                "native_id_attribute": ATTRIBUTE_RECORD_NO,
                "observed_at_attribute": ATTRIBUTE_RECORD_DATE,
                "fallback_time": None,
            }
        )

    def _adapter_view(
        self, attributes: dict[str, Any], report_day: date, record_no: str
    ) -> StateView:
        return replace(
            self._view,
            attributes={
                **attributes,
                ATTRIBUTE_RECORD_DATE: report_day,
                ATTRIBUTE_RECORD_NO: record_no,
            },
            integration=self._integration,
        )

    def _annotate(
        self,
        event: HealthEvent,
        attributes: dict[str, Any],
        record_no: str,
        report_day: date,
    ) -> HealthEvent | ConversionSkip:
        """补上适配器身份与通道信息；这些字段都不参与 eventId。"""
        channel = _text(attributes.get(ATTRIBUTE_SOURCE))
        raw_attributes: dict[str, Any] = {
            ATTRIBUTE_RECORD_NO: record_no,
            ATTRIBUTE_RECORD_DATE: report_day.isoformat(),
        }
        if channel is not None:
            raw_attributes[ATTRIBUTE_SOURCE] = channel
        payload = event.model_dump(mode="json", by_alias=True)
        payload["context"] = payload.get("context") or {}
        if channel is not None:
            payload["context"]["channel"] = channel
        payload["evidence"] = {"rawAttributes": raw_attributes}
        payload["provenance"] = {
            **(payload.get("provenance") or {}),
            "converter": CONVERTER_BMC_E6_HA,
        }
        try:
            return HealthEvent.model_validate(payload)
        except ValidationError:
            return ConversionSkip(REASON_EVENT_INVALID)


def _therapy_seconds(attributes: dict[str, Any]) -> float | None:
    """若实体属性带了治疗时长信号，换算成秒；0 表示这一晚没有治疗数据。"""
    raw = attributes.get("treatTime")
    if raw is not None and raw != "":
        try:
            return float(raw)
        except TypeError, ValueError:
            return None
    hours = attributes.get("treat_time_h")
    if hours is not None and hours != "":
        try:
            return float(hours) * 3600.0
        except TypeError, ValueError:
            return None
    return None


def _is_empty_record(event: HealthEvent, attributes: dict[str, Any]) -> bool:
    """空占位记录 = 无治疗时长，而不是“指标恰好为 0”。

    bmc-e6-ha 在采集侧会跳过 treatTime 为 0 的次日空记录，以免和真实的
    0 AHI 夜晚无法区分。适配器沿用同一信号：有 treatTime / treat_time_h
    时只看它是否为 0；否则仅当本条就是治疗时长且值为 0 时跳过。
    AHI、漏气率、评分等为 0 仍可能是有效读数，不得一律丢弃。
    """
    treat = _therapy_seconds(attributes)
    if treat is not None:
        return treat == 0
    if event.metric == "sleep.therapy_duration":
        return event.value == 0
    return False
