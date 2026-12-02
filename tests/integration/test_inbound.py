"""入站批量写入：鉴权、转换、幂等、响应与日志不含健康值。"""

from __future__ import annotations

import logging
from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized
from probatio import Invalid

from custom_components.openhealthrouter.const import DOMAIN
from custom_components.openhealthrouter.services import (
    MAX_INGEST_BATCH,
    SERVICE_INGEST_EVENTS,
)

VALUE = 88.8


async def _admin_context(hass: HomeAssistant) -> Context:
    user = await hass.auth.async_create_user("ohr-admin", group_ids=["system-admin"])
    return Context(user_id=user.id)


def _payload(make_event: Any, **overrides: Any) -> dict[str, Any]:
    event = make_event(**{"value": VALUE, **overrides})
    return event.model_dump(mode="json", by_alias=True)


async def _ingest(
    hass: HomeAssistant, events: list[Any], context: Context | None = None
) -> dict[str, Any]:
    result = await hass.services.async_call(
        DOMAIN,
        SERVICE_INGEST_EVENTS,
        {"events": events},
        blocking=True,
        return_response=True,
        context=context,
    )
    assert isinstance(result, dict)
    return result


async def test_batch_writes_dedupes_and_updates_projection(
    hass: HomeAssistant,
    setup_entry: Any,
    make_event: Any,
    read_events: Any,
) -> None:
    entry = await setup_entry([])
    context = await _admin_context(hass)
    batch = [_payload(make_event, value=70.0 + index) for index in range(3)]

    first = await _ingest(hass, batch, context)
    await hass.async_block_till_done()
    assert first == {
        "received": 3,
        "created": 3,
        "duplicates": 0,
        "rejected": [],
    }
    assert len(read_events(entry)) == 3
    assert entry.runtime_data.state.ingested_total == 3

    second = await _ingest(hass, batch, context)
    assert second["created"] == 0
    assert second["duplicates"] == 3
    assert entry.runtime_data.state.duplicates_total == 3


async def test_invalid_records_are_reported_by_index(
    hass: HomeAssistant, setup_entry: Any, make_event: Any, read_events: Any
) -> None:
    entry = await setup_entry([])
    context = await _admin_context(hass)
    good = _payload(make_event)
    bad = _payload(make_event)
    bad["value"] = "not-a-number"

    result = await _ingest(hass, [good, bad, "not-an-object"], context)

    assert result["received"] == 3
    assert result["created"] == 1
    assert result["rejected"] == [
        {"index": 1, "reason": "event_invalid"},
        {"index": 2, "reason": "record_not_object"},
    ]
    assert len(read_events(entry)) == 1


async def test_response_and_logs_do_not_leak_values(
    hass: HomeAssistant,
    setup_entry: Any,
    make_event: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await setup_entry([])
    context = await _admin_context(hass)
    bad = _payload(make_event)
    bad["value"] = "not-a-number"
    with caplog.at_level(logging.DEBUG):
        result = await _ingest(hass, [_payload(make_event), bad], context)

    assert str(VALUE) not in repr(result)
    assert f"{VALUE}" not in caplog.text
    assert "subject_local_1" not in caplog.text


async def test_admin_and_schema_are_required(
    hass: HomeAssistant, setup_entry: Any, make_event: Any, read_events: Any
) -> None:
    entry = await setup_entry([])
    with pytest.raises(Unauthorized):
        await _ingest(hass, [_payload(make_event)])

    context = await _admin_context(hass)
    # HA 把首个创建的用户提升为 owner，因此先建管理员再建普通用户
    plain = await hass.auth.async_create_user("ohr-plain", group_ids=["system-users"])
    assert plain.is_admin is False
    with pytest.raises(Unauthorized):
        await _ingest(hass, [_payload(make_event)], Context(user_id=plain.id))

    with pytest.raises(Invalid):
        await _ingest(hass, [], context)
    with pytest.raises(Invalid):
        await _ingest(hass, [{} for _ in range(MAX_INGEST_BATCH + 1)], context)
    assert read_events(entry) == []


async def test_service_is_removed_on_unload(
    hass: HomeAssistant, setup_entry: Any
) -> None:
    entry = await setup_entry([])
    assert hass.services.has_service(DOMAIN, SERVICE_INGEST_EVENTS)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert not hass.services.has_service(DOMAIN, SERVICE_INGEST_EVENTS)
