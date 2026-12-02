"""指标注册表与单位转换测试（tasks 1.1/1.2）。"""

import pytest

from custom_components.openhealthrouter.metrics import (
    ISSUE_CODES,
    LB_TO_KG,
    convert_unit,
    get_metric,
)


def test_registered_metrics() -> None:
    weight = get_metric("body.weight")
    assert weight is not None
    assert weight.canonical_unit == "kg"
    assert weight.allowed_units == frozenset({"kg", "lb"})
    assert get_metric("body.fat_percentage") is not None
    assert get_metric("body.bmi") is not None


def test_unregistered_metric_returns_none() -> None:
    assert get_metric("body.muscle_mass") is None


def test_issue_codes_closed_set() -> None:
    assert ISSUE_CODES == frozenset(
        {
            "estimated",
            "unit_converted",
            "subject_unconfirmed",
            "observed_time_from_ha_state",
            "missing_context",
        }
    )


@pytest.mark.parametrize(
    ("value", "from_unit", "to_unit", "expected"),
    [
        (72.4, "kg", "lb", 72.4 / LB_TO_KG),
        (160.0, "lb", "kg", 160.0 * LB_TO_KG),
        (72.4, "kg", "kg", 72.4),
    ],
)
def test_convert_supported_pairs(
    value: float, from_unit: str, to_unit: str, expected: float
) -> None:
    result = convert_unit(value, from_unit, to_unit, "body.weight")
    assert result is not None
    assert result == pytest.approx(expected, abs=1e-9)


def test_convert_round_trip() -> None:
    kg = convert_unit(160.0, "lb", "kg", "body.weight")
    assert kg is not None
    back = convert_unit(kg, "kg", "lb", "body.weight")
    assert back is not None
    assert back == pytest.approx(160.0, abs=1e-9)


@pytest.mark.parametrize(
    ("metric", "from_unit", "to_unit"),
    [
        ("body.weight", "jin", "kg"),
        ("body.weight", "kg", "jin"),
        ("body.fat_percentage", "%", "kg"),
        ("body.muscle_mass", "kg", "lb"),
    ],
)
def test_convert_unsupported_returns_none(
    metric: str, from_unit: str, to_unit: str
) -> None:
    assert convert_unit(72.4, from_unit, to_unit, metric) is None


# ---------- 注册表元数据（类别 / 聚合语义 / 值域） ----------


def test_every_spec_is_self_consistent() -> None:
    from custom_components.openhealthrouter.metrics import CATEGORIES, list_metrics

    for name, spec in list_metrics().items():
        assert spec.metric == name
        assert spec.canonical_unit in spec.allowed_units
        assert spec.category in CATEGORIES
        assert spec.aggregation in ("instant", "daily")
        low, high = spec.value_range
        assert low < high


def test_daily_and_instant_metrics_are_registered() -> None:
    from custom_components.openhealthrouter.metrics import list_metrics

    specs = list_metrics()
    assert specs["body.weight"].aggregation == "instant"
    for metric in (
        "sleep.apnea_hypopnea_index",
        "sleep.therapy_duration",
        "sleep.therapy_leak_rate",
        "sleep.therapy_score",
        "sleep.duration",
        "activity.steps",
        "cardiac.resting_heart_rate",
    ):
        assert specs[metric].aggregation == "daily"


@pytest.mark.parametrize(
    ("metric", "canonical", "category"),
    [
        ("sleep.apnea_hypopnea_index", "events/h", "sleep"),
        ("sleep.therapy_duration", "h", "sleep"),
        ("sleep.therapy_leak_rate", "L/min", "sleep"),
        ("sleep.therapy_score", "score", "sleep"),
        ("sleep.duration", "h", "sleep"),
        ("activity.steps", "steps", "activity"),
        ("cardiac.resting_heart_rate", "bpm", "vitals"),
    ],
)
def test_new_metric_registry_rows(metric: str, canonical: str, category: str) -> None:
    spec = get_metric(metric)
    assert spec is not None
    assert spec.canonical_unit == canonical
    assert spec.category == category


def test_minutes_convert_to_hours() -> None:
    for metric in ("sleep.therapy_duration", "sleep.duration"):
        hours = convert_unit(437.0, "min", "h", metric)
        assert hours is not None
        assert hours == pytest.approx(437.0 / 60.0, abs=1e-9)
        back = convert_unit(hours, "h", "min", metric)
        assert back is not None
        assert back == pytest.approx(437.0, abs=1e-9)


def test_value_range_is_looked_up_by_canonical_unit() -> None:
    from custom_components.openhealthrouter.metrics import value_in_range

    steps = get_metric("activity.steps")
    assert steps is not None
    assert value_in_range(steps, 8421.0)
    assert value_in_range(steps, 0.0)
    assert not value_in_range(steps, -1.0)
    assert not value_in_range(steps, 250000.0)
