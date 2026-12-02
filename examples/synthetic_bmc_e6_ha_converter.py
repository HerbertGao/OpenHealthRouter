"""合成 bmc-e6-ha 适配器样板。

演示同一设备、同一 `record_no` 的同一指标经 ble / cloud / mini_ble 到达时
得到同一个 `eventId`：通道只进 `context.channel`，不参与身份。
数据全部虚构，不读取真实实体，也不连接 Home Assistant。
运行：uv run python examples/synthetic_bmc_e6_ha_converter.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from custom_components.openhealthrouter.bmc_e6_ha import (  # noqa: E402
    BmcE6HaConverter,
)
from custom_components.openhealthrouter.converters import (  # noqa: E402
    ConversionSkip,
)
from custom_components.openhealthrouter.mapping import (  # noqa: E402
    EntityMapping,
    StateView,
)

ENTITY = "sensor.synthetic_bmc_e6_ahi"
TIMEZONE = "Asia/Shanghai"
RECORD_NO = "synthetic-record-0001"
RECORD_DATE = "2026-11-11"
CHANNELS = ("ble", "cloud", "mini_ble")
VALUES = ("6.4", "6.5", "6.6")

MAPPING = EntityMapping(
    mapping_id=f"{ENTITY}::sleep.apnea_hypopnea_index",
    source_entity=ENTITY,
    subject_ref="subject_local_1",
    metric="sleep.apnea_hypopnea_index",
    unit="events/h",
    adapter="bmc-e6-ha",
    device_ref="device_local_1",
    provenance_type="observation",
)


def _view(channel: str, value: str) -> StateView:
    return StateView(
        entity_id=ENTITY,
        state=value,
        attributes={
            "unit_of_measurement": "events/h",
            "record_no": RECORD_NO,
            "record_date": RECORD_DATE,
            "source": channel,
        },
        last_changed=datetime(2026, 11, 12, 9, 0, 1, tzinfo=ZoneInfo(TIMEZONE)),
        timezone_name=TIMEZONE,
        integration="synthetic_bmc_e6_ha",
    )


def main() -> None:
    rows = []
    for channel, value in zip(CHANNELS, VALUES, strict=True):
        result = BmcE6HaConverter(MAPPING, _view(channel, value)).convert()
        if isinstance(result, ConversionSkip):
            raise SystemExit(f"合成记录转换失败: {result.reason}")
        rows.append(
            {
                "channel": result.context["channel"],
                "eventId": result.event_id,
                "observedAt": result.observed_at.model_dump(mode="json", by_alias=True),
                "nativeId": result.source.native_id,
                "converter": result.provenance.converter,
            }
        )
    print(json.dumps(rows, indent=2, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
