"""外部记录 -> HealthEvent 的转换协议。

把转换与 HA 实体适配器分开：HA 适配器只是第一个实现，入站批量接口用同一协议
接入已规范化事件。fhir_bundle 仅预留种类名，不引入 FHIR 运行时依赖。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Protocol

from pydantic import ValidationError

from .mapping import (
    REASON_CODES,
    REASON_EVENT_INVALID,
    EntityMapping,
    Skipped,
    StateView,
    map_state_to_event,
)
from .models import HealthEvent

KIND_HA_ENTITY = "ha_entity"
KIND_WEBHOOK_BATCH = "webhook_batch"
KIND_MANUAL_SERVICE = "manual_service"
KIND_FHIR_BUNDLE = "fhir_bundle"  # 预留：接口注释之外不实现 FHIR 解析

CONVERTER_BMC_E6_HA = "bmc-e6-ha-adapter@1"
"""bmc-e6-ha 适配器写入的 `provenance.converter`，与通用 entity-mapper 区分。"""

REASON_RECORD_NOT_OBJECT = "record_not_object"
# 适配器专用跳过原因：缺原生记录 ID、空占位记录
REASON_NATIVE_ID_MISSING = "native_id_missing"
REASON_RECORD_EMPTY = "record_empty"
CONVERSION_REASONS: frozenset[str] = frozenset(
    {
        REASON_RECORD_NOT_OBJECT,
        REASON_EVENT_INVALID,
        REASON_NATIVE_ID_MISSING,
        REASON_RECORD_EMPTY,
    }
)


class ConverterUnavailable(ValueError):
    """请求的转换器种类尚未实现。"""


@dataclass(frozen=True)
class ConversionSkip:
    """转换失败：只保留原因码，不带任何字段值。"""

    reason: str

    def __post_init__(self) -> None:
        if self.reason not in REASON_CODES | CONVERSION_REASONS:
            raise ValueError(f"未注册的转换原因码: {self.reason}")


class IngestConverter(Protocol):
    """一个已绑定输入的转换器：调用一次产出一个事件。"""

    kind: ClassVar[str]

    def convert(self) -> HealthEvent | ConversionSkip: ...


class HaEntityConverter:
    """HA 实体适配器：薄包装既有 `map_state_to_event`，行为保持不变。"""

    kind: ClassVar[str] = KIND_HA_ENTITY

    def __init__(self, mapping: EntityMapping, view: StateView) -> None:
        self._mapping = mapping
        self._view = view

    def convert(self) -> HealthEvent | ConversionSkip:
        result = map_state_to_event(self._mapping, self._view)
        if isinstance(result, Skipped):
            return ConversionSkip(result.reason)
        return result


class NormalizedEventConverter:
    """已规范化事件：输入是 HealthEvent 的 JSON 形态（camelCase）。"""

    kind: ClassVar[str] = KIND_MANUAL_SERVICE

    def __init__(self, record: Any) -> None:
        self._record = record

    def convert(self) -> HealthEvent | ConversionSkip:
        if not isinstance(self._record, Mapping):
            return ConversionSkip(REASON_RECORD_NOT_OBJECT)
        try:
            return HealthEvent.model_validate(dict(self._record))
        except ValidationError:
            return ConversionSkip(REASON_EVENT_INVALID)


class WebhookBatchConverter(NormalizedEventConverter):
    """预留的批量入站转换器：与已规范化事件同形。"""

    kind: ClassVar[str] = KIND_WEBHOOK_BATCH


def converter_for(kind: str, record: Any) -> IngestConverter:
    """按种类名构造转换器；未实现的种类明确拒绝。"""
    if kind == KIND_WEBHOOK_BATCH:
        return WebhookBatchConverter(record)
    if kind == KIND_MANUAL_SERVICE:
        return NormalizedEventConverter(record)
    # KIND_FHIR_BUNDLE 及其它种类：不猜测字段，不引入运行时依赖。
    raise ConverterUnavailable(kind)
