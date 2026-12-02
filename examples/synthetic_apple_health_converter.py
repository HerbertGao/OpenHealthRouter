"""合成 Apple Health 导出样板转换器（IngestConverter 示例）。

演示第二个非 HA 来源：记录只有日期时保持 `precision: day`，
`source.kind` 用来源自己的稳定标识。数据全部虚构，不读取真实导出。
运行：uv run python examples/synthetic_apple_health_converter.py
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, ClassVar

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from custom_components.openhealthrouter.converters import (  # noqa: E402
    ConversionSkip,
    IngestConverter,
)
from custom_components.openhealthrouter.models import HealthEvent  # noqa: E402

KIND = "apple_health_export"
_TIMEZONE = "Asia/Shanghai"
_REQUIRED = ("metric", "value", "unit", "day", "native_id", "provenance", "issues")

RECORDS: list[dict[str, Any]] = [
    {
        "metric": "body.weight",
        "value": 70.1,
        "unit": "kg",
        "day": date(2026, 11, 12),
        "native_id": "synthetic-export-weight-0001",
        "provenance": "observation",
        "issues": [],
    },
    {
        "metric": "body.bmi",
        "value": 22.9,
        "unit": "kg/m²",
        "day": date(2026, 11, 12),
        "native_id": "synthetic-export-bmi-0001",
        "provenance": "derived.vendor",
        "issues": ["estimated"],
    },
]


class SyntheticAppleHealthConverter:
    """把一条只含日期的合成导出记录转成事件。"""

    kind: ClassVar[str] = KIND

    def __init__(self, record: Any) -> None:
        self._record = record

    def convert(self) -> HealthEvent | ConversionSkip:
        if not isinstance(self._record, Mapping):
            return ConversionSkip("record_not_object")
        if set(_REQUIRED) - set(self._record):
            return ConversionSkip("record_not_object")
        record = self._record
        try:
            return HealthEvent.model_validate(
                {
                    "schemaVersion": "1.0",
                    "subjectRef": "subject_local_1",
                    "metric": record["metric"],
                    "value": record["value"],
                    "unit": record["unit"],
                    "observedAt": {
                        "start": record["day"].isoformat(),
                        "precision": "day",
                        "timezone": _TIMEZONE,
                    },
                    "recordedAt": datetime(2026, 11, 12, 12, 0, tzinfo=UTC).isoformat(),
                    "source": {"kind": KIND, "nativeId": record["native_id"]},
                    "provenance": {
                        "type": record["provenance"],
                        "converter": "apple-health-sample@1",
                    },
                    "quality": {"issues": record["issues"]},
                }
            )
        except ValueError:
            # 结构或注册表不允许：只返回原因码，不回传记录值
            return ConversionSkip("event_invalid")


def main() -> None:
    converters: list[IngestConverter] = [
        SyntheticAppleHealthConverter(record) for record in RECORDS
    ]
    events = []
    for converter in converters:
        result = converter.convert()
        if isinstance(result, ConversionSkip):
            raise SystemExit(f"合成记录转换失败: {result.reason}")
        events.append(result)
    payload = {
        "events": [event.model_dump(mode="json", by_alias=True) for event in events]
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
