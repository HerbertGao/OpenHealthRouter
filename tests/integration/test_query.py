"""只读查询服务：筛选、上限、鉴权与"不写存储"。

数据全为合成值（见 tests/fixtures/synthetic/README.md）。
"""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from probatio import Invalid

from custom_components.openhealthrouter.const import DOMAIN
from custom_components.openhealthrouter.services import (
    DEFAULT_QUERY_LIMIT,
    MAX_QUERY_LIMIT,
    SERVICE_QUERY_EVENTS,
)


async def _admin_context(hass: HomeAssistant) -> Context:
    user = await hass.auth.async_create_user("ohr-admin", group_ids=["system-admin"])
    return Context(user_id=user.id)


async def _query(
    hass: HomeAssistant, data: dict[str, Any], context: Context | None = None
) -> dict[str, Any]:
    result = await hass.services.async_call(
        DOMAIN,
        SERVICE_QUERY_EVENTS,
        data,
        blocking=True,
        return_response=True,
        context=context,
    )
    assert isinstance(result, dict)
    return result


def _window(start: str, precision: str = "second") -> dict[str, Any]:
    return {"start": start, "precision": precision, "timezone": "Asia/Shanghai"}


def _seed(make_event: Any) -> list[Any]:
    return [
        make_event(
            observedAt=_window("2026-11-10T08:00:00+08:00"),
            subjectRef="subject_local_1",
            value=72.4,
        ),
        make_event(
            observedAt=_window("2026-11-12T08:00:00+08:00"),
            subjectRef="subject_local_1",
            value=73.1,
        ),
        make_event(
            observedAt=_window("2026-11-12T08:00:00+08:00"),
            subjectRef="subject_local_2",
            value=61.2,
        ),
        make_event(
            observedAt=_window("2026-11-11", "day"),
            metric="activity.steps",
            value=8421,
            unit="steps",
        ),
    ]


async def test_filters_by_subject_metric_and_window(
    hass: HomeAssistant,
    setup_entry: Any,
    make_event: Any,
    seed_events: Any,
) -> None:
    entry = await setup_entry([])
    await seed_events(entry, _seed(make_event))
    context = await _admin_context(hass)

    result = await _query(
        hass,
        {
            "subject_ref": "subject_local_1",
            "metric": ["body.weight"],
            "since": "2026-11-11T00:00:00+08:00",
            "until": "2026-11-13T00:00:00+08:00",
        },
        context,
    )

    assert result["total"] == 1
    assert result["returned"] == 1
    assert result["limit"] == DEFAULT_QUERY_LIMIT
    event = result["events"][0]
    assert event["subjectRef"] == "subject_local_1"
    assert event["metric"] == "body.weight"
    assert event["value"] == 73.1
    assert "observedAt" in event


async def test_only_reads_and_respects_limit(
    hass: HomeAssistant,
    setup_entry: Any,
    make_event: Any,
    seed_events: Any,
    read_events: Any,
) -> None:
    entry = await setup_entry([])
    seeded = _seed(make_event)
    await seed_events(entry, seeded)
    before = {event.event_id for event in read_events(entry)}
    context = await _admin_context(hass)

    result = await _query(hass, {"limit": 2}, context)

    assert result["total"] == len(seeded)
    assert result["returned"] == 2
    # 最新观察在前
    assert result["events"][0]["observedAt"]["start"] == "2026-11-12T08:00:00+08:00"
    assert {event.event_id for event in read_events(entry)} == before


async def test_admin_and_input_bounds_are_enforced(
    hass: HomeAssistant,
    setup_entry: Any,
    make_event: Any,
    seed_events: Any,
) -> None:
    entry = await setup_entry([])
    await seed_events(entry, _seed(make_event))

    with pytest.raises(Unauthorized):
        await _query(hass, {})

    context = await _admin_context(hass)
    plain = await hass.auth.async_create_user("ohr-plain", group_ids=["system-users"])
    assert plain.is_admin is False
    with pytest.raises(Unauthorized):
        await _query(hass, {}, Context(user_id=plain.id))

    for bad_limit in (0, MAX_QUERY_LIMIT + 1):
        with pytest.raises(Invalid):
            await _query(hass, {"limit": bad_limit}, context)

    with pytest.raises(ServiceValidationError):
        await _query(hass, {"metric": ["body.muscle_mass"]}, context)
    with pytest.raises(ServiceValidationError):
        await _query(hass, {"since": "2026-11-11T00:00:00"}, context)


async def test_service_is_removed_on_unload(
    hass: HomeAssistant, setup_entry: Any
) -> None:
    entry = await setup_entry([])
    assert hass.services.has_service(DOMAIN, SERVICE_QUERY_EVENTS)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert not hass.services.has_service(DOMAIN, SERVICE_QUERY_EVENTS)
