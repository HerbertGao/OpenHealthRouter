"""bmc-e6-ha 专用适配器：读它已经写在实体上的属性，产出日汇总事件。

设计依据：openspec/changes/bmc-e6-ha-adapter/design.md D1–D6。
不重写 bmc-e6-ha 的采集逻辑，只做接收与映射：

- 属性契约由 bmc-e6-ha 决定：`record_no`、`record_date`、`source`（ble / cloud /
  mini_ble / day / card）。治疗实体的 `treatTime` / `treat_time_h` / `runTime`
  只在判断空占位记录时读取。
- 实体选择仍由映射的 `source_entity` 决定，这里不猜任何实体 ID。
- 治疗类指标：`record_no` → `source.nativeId`；`record_date` → 观察日（日精度）。
- 云端评分（`sleep.therapy_score`）固定按报告日去重：原生 ID 只取合法
  `report_key`（`day:` + ISO 日期）或自拼 `day:{record_date}`；`record_no` 可进
  证据，不进身份。同一报告日无论是否带 `record_no` / `report_key` 形状变化，
  `eventId` 不变。
- 上游可能新增的 `report_id` 暂不读取、不进身份。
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
ATTRIBUTE_REPORT_KEY = "report_key"
ATTRIBUTE_SOURCE = "source"
ATTRIBUTE_RUN_TIME = "runTime"

METRIC_THERAPY_SCORE = "sleep.therapy_score"
DAY_KEY_PREFIX = "day:"


def _text(value: Any) -> str | None:
    """属性转非空文本；record_no 可能是整数，不能被丢掉。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, int):
        return str(value)
    return None


def _report_key(attributes: dict[str, Any]) -> str | None:
    """评分日键：只接受 `day:` + 合法 ISO 日期；card、空白、非法日期均忽略。"""
    value = attributes.get(ATTRIBUTE_REPORT_KEY)
    if not isinstance(value, str):
        return None
    key = value.strip()
    if not key.startswith(DAY_KEY_PREFIX):
        return None
    try:
        day = date.fromisoformat(key.removeprefix(DAY_KEY_PREFIX))
    except ValueError:
        return None
    # 归一成与自拼值完全同形，上游给基本格式也不会把同一天分裂成两个事件
    return f"{DAY_KEY_PREFIX}{day.isoformat()}"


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
        is_score = self._mapping.metric == METRIC_THERAPY_SCORE
        report_key = _report_key(attributes) if is_score else None
        if is_score:
            if report_key is not None:
                native_id = report_key
                raw_native: dict[str, Any] = {ATTRIBUTE_REPORT_KEY: report_key}
            else:
                native_id = None
                raw_native = {}
        elif record_no is not None:
            native_id = record_no
            raw_native = {ATTRIBUTE_RECORD_NO: record_no}
        else:
            # 非评分指标不读 report_key；也不能用内容散列兜底，
            # 那会把同一记录的不同通道算成不同事件
            return ConversionSkip(REASON_NATIVE_ID_MISSING)
        raw_date = attributes.get(ATTRIBUTE_RECORD_DATE)
        if raw_date is None or (isinstance(raw_date, str) and not raw_date.strip()):
            return ConversionSkip(REASON_TIME_UNAVAILABLE)
        report_day = _report_day(raw_date)
        if report_day is None:
            return ConversionSkip(REASON_TIME_NOT_PARSEABLE)
        if native_id is None:
            # 与 report_key 完全同形，上游以后补上该属性时同日 eventId 不变
            native_id = f"{DAY_KEY_PREFIX}{report_day.isoformat()}"

        converted = map_state_to_event(
            self._adapter_mapping(),
            self._adapter_view(attributes, report_day, native_id),
        )
        if isinstance(converted, Skipped):
            return ConversionSkip(converted.reason)
        if _is_empty_record(converted, attributes):
            return ConversionSkip(REASON_RECORD_EMPTY)
        return self._annotate(converted, attributes, raw_native, report_day)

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
        self, attributes: dict[str, Any], report_day: date, native_id: str
    ) -> StateView:
        return replace(
            self._view,
            attributes={
                **attributes,
                ATTRIBUTE_RECORD_DATE: report_day,
                ATTRIBUTE_RECORD_NO: native_id,
            },
            integration=self._integration,
        )

    def _annotate(
        self,
        event: HealthEvent,
        attributes: dict[str, Any],
        raw_native: dict[str, Any],
        report_day: date,
    ) -> HealthEvent | ConversionSkip:
        """补上适配器身份与通道信息；这些字段都不参与 eventId。"""
        channel = _text(attributes.get(ATTRIBUTE_SOURCE))
        raw_attributes: dict[str, Any] = {
            **raw_native,
            ATTRIBUTE_RECORD_DATE: report_day.isoformat(),
        }
        record_no_evidence = _text(attributes.get(ATTRIBUTE_RECORD_NO))
        if record_no_evidence is not None:
            raw_attributes[ATTRIBUTE_RECORD_NO] = record_no_evidence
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
    """若实体属性带了治疗时长信号，换算成秒；0 表示这一晚没有治疗数据。

    治疗实体带 `treatTime` / `treat_time_h`，只有 `runTime` 秒数；三者按此
    优先级取第一个有效值。
    """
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
    seconds = attributes.get(ATTRIBUTE_RUN_TIME)
    if seconds is not None and seconds != "":
        try:
            return float(seconds)
        except TypeError, ValueError:
            return None
    return None


def _is_empty_record(event: HealthEvent, attributes: dict[str, Any]) -> bool:
    """空占位记录 = 无治疗时长，而不是“指标恰好为 0”。

    bmc-e6-ha 在采集侧会跳过 treatTime 为 0 的次日空记录，以免和真实的
    0 AHI 夜晚无法区分。适配器沿用同一信号：有 treatTime / treat_time_h /
    runTime 时只看它是否为 0；否则仅当本条就是治疗时长且值为 0 时跳过。
    AHI、漏气率、评分等为 0 仍可能是有效读数，不得一律丢弃。
    """
    treat = _therapy_seconds(attributes)
    if treat is not None:
        return treat == 0
    if event.metric == "sleep.therapy_duration":
        return event.value == 0
    return False
