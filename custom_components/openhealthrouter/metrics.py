"""指标注册表、质量代码注册表与确定性单位转换（闭集）。

新增指标 = 注册表加一行（兼容变更，不升 schemaVersion 主版本）。
canonical 单位、允许单位、换算、合理取值范围、类别与聚合语义都只在这里声明，
映射、契约校验和文档都查这张表，不在别处复制第二份。
不在本模块做任何医学判断：取值范围只用于拦住明显非物理的数值（如负体重、步数 99 万）。
"""

from dataclasses import dataclass
from typing import Literal

LB_TO_KG = 0.45359237
MINUTES_PER_HOUR = 60.0

# 首期质量代码闭集（spec: 来源、派生与质量标记）
ISSUE_CODES: frozenset[str] = frozenset(
    {
        "estimated",
        "unit_converted",
        "subject_unconfirmed",
        "observed_time_from_ha_state",
        "missing_context",
    }
)

Aggregation = Literal["instant", "daily"]
"""instant：单次测量；daily：日汇总（observedAt.precision 通常为 day）。

聚合语义是描述性元数据：契约不据此拒绝事件，因为同一天也可能有多次瞬时测量。
"""

CATEGORIES: frozenset[str] = frozenset({"body", "sleep", "activity", "vitals"})


@dataclass(frozen=True)
class MetricSpec:
    """单个指标的注册表记录。

    allowed_units 含 canonical_unit；convert_unit 仅支持显式列出的转换对。
    value_range 是闭区间，按 canonical_unit 判定，只拦非物理值。
    """

    metric: str
    allowed_units: frozenset[str]
    canonical_unit: str
    category: str
    aggregation: Aggregation
    value_range: tuple[float, float]

    def __post_init__(self) -> None:
        if self.category not in CATEGORIES:
            raise ValueError(f"未注册的指标类别: {self.category}")
        if self.canonical_unit not in self.allowed_units:
            raise ValueError(f"canonical 单位不在允许集合: {self.metric}")
        low, high = self.value_range
        if low >= high:
            raise ValueError(f"取值范围必须递增: {self.metric}")


def _specs() -> tuple[MetricSpec, ...]:
    """注册表本体：一行一个指标，按类别分组。"""
    return (
        # 体重与体成分（体脂秤）
        MetricSpec(
            "body.weight",
            frozenset({"kg", "lb"}),
            "kg",
            "body",
            "instant",
            (0.5, 500.0),
        ),
        MetricSpec(
            "body.fat_percentage", frozenset({"%"}), "%", "body", "instant", (1.0, 75.0)
        ),
        MetricSpec(
            "body.bmi", frozenset({"kg/m²"}), "kg/m²", "body", "instant", (5.0, 100.0)
        ),
        # 睡眠治疗（瑞迈特/BMC 类设备，按报告日聚合）
        MetricSpec(
            "sleep.apnea_hypopnea_index",
            frozenset({"events/h"}),
            "events/h",
            "sleep",
            "daily",
            (0.0, 150.0),
        ),
        MetricSpec(
            "sleep.therapy_duration",
            frozenset({"h", "min"}),
            "h",
            "sleep",
            "daily",
            (0.0, 24.0),
        ),
        MetricSpec(
            "sleep.therapy_leak_rate",
            frozenset({"L/min"}),
            "L/min",
            "sleep",
            "daily",
            (0.0, 120.0),
        ),
        MetricSpec(
            "sleep.therapy_score",
            frozenset({"score"}),
            "score",
            "sleep",
            "daily",
            (0.0, 100.0),
        ),
        # 日汇总（Apple Health / HA Companion 健康传感器）
        MetricSpec(
            "sleep.duration",
            frozenset({"h", "min"}),
            "h",
            "sleep",
            "daily",
            (0.0, 24.0),
        ),
        MetricSpec(
            "activity.steps",
            frozenset({"steps"}),
            "steps",
            "activity",
            "daily",
            (0.0, 200000.0),
        ),
        MetricSpec(
            "cardiac.resting_heart_rate",
            frozenset({"bpm"}),
            "bpm",
            "vitals",
            "daily",
            (20.0, 250.0),
        ),
    )


_METRICS: dict[str, MetricSpec] = {spec.metric: spec for spec in _specs()}

# 显式转换表：(metric, from_unit, to_unit) -> 系数，to = from * factor
_CONVERSIONS: dict[tuple[str, str, str], float] = {
    ("body.weight", "lb", "kg"): LB_TO_KG,
    ("body.weight", "kg", "lb"): 1.0 / LB_TO_KG,
    ("sleep.therapy_duration", "min", "h"): 1.0 / MINUTES_PER_HOUR,
    ("sleep.therapy_duration", "h", "min"): MINUTES_PER_HOUR,
    ("sleep.duration", "min", "h"): 1.0 / MINUTES_PER_HOUR,
    ("sleep.duration", "h", "min"): MINUTES_PER_HOUR,
}


def get_metric(name: str) -> MetricSpec | None:
    """查询指标；未注册返回 None。"""
    return _METRICS.get(name)


def list_metrics() -> dict[str, MetricSpec]:
    """返回已注册指标的副本（供表单与校验遍历，不暴露内部字典）。"""
    return dict(_METRICS)


def convert_unit(
    value: float, from_unit: str, to_unit: str, metric: str
) -> float | None:
    """按注册表显式转换对换算；恒等转换原样返回；不支持返回 None。"""
    if from_unit == to_unit:
        return value
    factor = _CONVERSIONS.get((metric, from_unit, to_unit))
    if factor is None:
        return None
    return value * factor


def value_in_range(spec: MetricSpec, value: float) -> bool:
    """按 canonical 单位判定是否落在注册表闭区间内。"""
    low, high = spec.value_range
    return low <= value <= high
