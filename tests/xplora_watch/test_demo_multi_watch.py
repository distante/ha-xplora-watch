"""The multi-watch demo account: one sign-in that owns two watches ("Ella" and "Finn").

Additive to the six single-watch demo accounts (`test_demo_accounts.py`, untouched): it exists so
tests can exercise several watches on ONE account -- one coordinator refreshing two watches -- which
is where overlapping refreshes used to mix watch values. Every visible value differs between the
two watches, so a mix-up can't hide behind identical numbers.
"""

from __future__ import annotations

import asyncio
import dataclasses
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import CONF_EMAIL, CONF_LANGUAGE, CONF_PASSWORD, CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.xplora_watch import demo
from custom_components.xplora_watch.const import (
    CONF_HOME_SAFEZONE,
    CONF_MAPS,
    CONF_MESSAGE,
    CONF_REMOVE_MESSAGE,
    CONF_TIMEZONE,
    CONF_USERLANG,
    CONF_WATCHES,
    DEMO_ACCOUNT_EMAIL,
    DEMO_CONTACT_ACCOUNT_EMAIL,
    DEMO_ERROR_ACCOUNT_EMAIL,
    DEMO_MULTI_WATCH_ACCOUNT_EMAIL,
    DEMO_OFFLINE_ACCOUNT_EMAIL,
    DEMO_SECOND_PARENT_ACCOUNT_EMAIL,
    DEMO_STALE_ACCOUNT_EMAIL,
    DOMAIN,
    MAPS,
)
from custom_components.xplora_watch.coordinator import XploraDataUpdateCoordinator
from custom_components.xplora_watch.demo import (
    DEMO_CONTACT_WUID,
    DEMO_ERROR_WUID,
    DEMO_OFFLINE_WUID,
    DEMO_SECOND_PARENT_WUID,
    DEMO_SIBLING_A_WUID,
    DEMO_SIBLING_B_WUID,
    DEMO_STALE_WUID,
    DEMO_WUID,
    DemoPyXploraApi,
    is_demo_account,
    make_controller,
)

EMAIL = DEMO_MULTI_WATCH_ACCOUNT_EMAIL
A, B = DEMO_SIBLING_A_WUID, DEMO_SIBLING_B_WUID
_SINGLE_WATCH_ACCOUNTS = [
    (DEMO_ACCOUNT_EMAIL, DEMO_WUID),
    (DEMO_SECOND_PARENT_ACCOUNT_EMAIL, DEMO_SECOND_PARENT_WUID),
    (DEMO_CONTACT_ACCOUNT_EMAIL, DEMO_CONTACT_WUID),
    (DEMO_OFFLINE_ACCOUNT_EMAIL, DEMO_OFFLINE_WUID),
    (DEMO_ERROR_ACCOUNT_EMAIL, DEMO_ERROR_WUID),
    (DEMO_STALE_ACCOUNT_EMAIL, DEMO_STALE_WUID),
]


async def _controller(email: str = EMAIL, ids: list[str] | None = None) -> DemoPyXploraApi:
    controller = make_controller(email=email, password="x", userLang="en-GB", timeZone="Europe/Berlin")
    assert isinstance(controller, DemoPyXploraApi)
    await controller.init()
    await controller.setDevices(ids)
    return controller


async def test_each_watch_on_an_account_gets_its_own_chat_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    """Chat message ids stay unique across every watch on one account, whatever the watch ids are.

    A third watch whose id ends in the same digit as Finn's (8 and 18) must not reuse Finn's ids,
    or the message card would treat their messages as the same ones.
    """
    profile = demo._PROFILES[EMAIL]
    finn = profile.extra_watches[0]
    third = dataclasses.replace(finn, wuid="00000000-0000-0000-0000-000000000018", child_name="Third")
    monkeypatch.setitem(demo._PROFILES, EMAIL, dataclasses.replace(profile, extra_watches=(finn, third)))
    controller = await _controller()

    ids: dict[str, set[str]] = {}
    for wuid in (A, B, third.wuid):
        chats = await controller.getWatchChatsRaw(wuid)
        ids[wuid] = {chat["msgId"] for chat in chats["list"]}
    for one, other in ((A, B), (A, third.wuid), (B, third.wuid)):
        assert not ids[one] & ids[other], f"watches ...{one[-2:]} and ...{other[-2:]} share chat ids {ids[one] & ids[other]}"


def _shown(device: dict) -> dict[str, Any]:
    """The per-watch values a user sees, by name, read from a `getDevice` status dict."""
    return {
        "steps": device["getWatchUserSteps"]["day"],
        "xcoin": device["getWatchUserXCoins"],
        "imei": device["getWatches"]["imei"],
        "lat": device["lat"],
        "lng": device["lng"],
        "poi": device["poi"],
        "battery": device["watch_battery"],
        "unread": device["unreadChatMessageCount"],
        "os_version": device["getWatches"]["osVersion"],
        "alarms": len(device["getWatchAlarm"]),
        "silents": len(device["getSilentTime"]),
    }


def _shown_in_entry(entry: dict) -> dict[str, Any]:
    """The same values, by the same names, read from a coordinator watch entry."""
    return {
        "steps": entry["step_day"],
        "xcoin": entry["xcoin"],
        "imei": entry["imei"],
        "lat": entry["lat"],
        "lng": entry["lng"],
        "poi": entry["poi"],
        "battery": entry["battery"],
        "unread": entry["unreadMsg"],
        "os_version": entry["os_version"],
        "alarms": len(entry["alarm"]),
        "silents": len(entry["silent"]),
    }


def test_multi_watch_sentinel_is_a_demo_account() -> None:
    assert is_demo_account(EMAIL) is True
    assert is_demo_account(EMAIL.upper()) is True


async def test_multi_watch_account_owns_two_watches_with_distinct_values() -> None:
    controller = await _controller()

    assert controller.getWatchUserIDs() == [A, B]
    assert controller.getWatchUserNames() == ["Ella", "Finn"]
    shown_a, shown_b = _shown(controller.getDevice(A)), _shown(controller.getDevice(B))
    # Every shown value differs, so a mix-up between the two can never look correct.
    shared = [name for name, value in shown_a.items() if shown_b[name] == value]
    assert shared == [], f"Ella and Finn show the same {shared}"
    # Both watches belong to the same Guardian account.
    assert controller.getDevice(A)["guardianType"] == controller.getDevice(B)["guardianType"] == "FIRST"


async def test_multi_watch_account_refreshes_only_the_requested_watch() -> None:
    controller = await _controller()

    assert await controller.setDevices([B]) == [B]
    assert await controller.setDevices([A]) == [A]


async def test_multi_watch_account_serves_each_watch_its_own_fix() -> None:
    controller = await _controller()

    fix_a = (await controller.loadWatchLocation(A))["watch_last_location"]
    fix_b = (await controller.loadWatchLocation(B))["watch_last_location"]
    assert (fix_a["lat"], fix_a["lng"], fix_a["poi"]) == (controller.getDevice(A)["lat"], controller.getDevice(A)["lng"], "Hansa-Park")
    assert (fix_b["lat"], fix_b["lng"], fix_b["poi"]) == (
        controller.getDevice(B)["lat"],
        controller.getDevice(B)["lng"],
        "Movie Park Germany",
    )


@pytest.mark.parametrize(("email", "wuid"), _SINGLE_WATCH_ACCOUNTS)
async def test_single_watch_accounts_are_unchanged(email: str, wuid: str) -> None:
    """The six existing accounts keep their exact behaviour: one watch, shared IMEI, `ids` ignored."""
    controller = await _controller(email)

    assert controller.getWatchUserIDs() == [wuid]
    assert controller.getDevice(wuid)["getWatches"]["imei"] == "000000000000000"
    assert await controller.setDevices(["some-unknown-watch"]) == [wuid]
    # The per-watch demo values the multi-watch account varies keep their single-watch defaults.
    shown = _shown(controller.getDevice(wuid))
    varied = {name: shown[name] for name in ("unread", "os_version", "alarms", "silents")}
    assert varied == {"unread": 1, "os_version": "1.0.0-demo", "alarms": 2, "silents": 2}


def _entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Xplora®",
        unique_id=EMAIL,
        data={CONF_EMAIL: EMAIL, CONF_PASSWORD: "x", CONF_USERLANG: "en-GB", CONF_TIMEZONE: "Europe/Berlin", CONF_LANGUAGE: "en"},
        options={
            CONF_WATCHES: [A, B],
            CONF_MAPS: MAPS[0],
            CONF_SCAN_INTERVAL: 0,
            CONF_MESSAGE: 10,
            CONF_REMOVE_MESSAGE: False,
            CONF_HOME_SAFEZONE: "off",
        },
    )
    entry.add_to_hass(hass)
    return entry


async def _set_up(hass: HomeAssistant) -> XploraDataUpdateCoordinator:
    entry = _entry(hass)
    with patch("custom_components.xplora_watch.create_www_directory", new=AsyncMock()):
        assert await hass.config_entries.async_setup(entry.entry_id) is True  # no network mocks: offline
        await hass.async_block_till_done()
    return hass.data[DOMAIN][entry.entry_id]


async def test_multi_watch_entry_sets_up_network_free_with_two_devices(hass: HomeAssistant) -> None:
    coordinator = await _set_up(hass)

    registry = dr.async_get(hass)
    for wuid in (A, B):
        assert registry.async_get_device(identifiers={(DOMAIN, f"{EMAIL}_{wuid}")}) is not None
    assert coordinator.data[A]["step_day"] != coordinator.data[B]["step_day"]


async def test_overlapping_refreshes_on_the_multi_watch_account_keep_each_watch_own_values(hass: HomeAssistant) -> None:
    """Two overlapping single-watch refreshes on the real demo account each get their own watch.

    Both demo watches answer the locate request, so each refresh waits between overlaying the fresh
    fix and reading it back (shortened here) -- the window in which shared per-watch state used to
    be overwritten by the other refresh.
    """
    coordinator = await _set_up(hass)
    controller = coordinator.controller
    expected = {wuid: _shown(controller.getDevice(wuid)) for wuid in (A, B)}

    with patch("custom_components.xplora_watch.coordinator.LOCATE_POLL_DELAYS", (0.05, 0.05)):
        data_a, data_b = await asyncio.gather(
            coordinator.data_loop([A], 10, False, include_chats=False),
            coordinator.data_loop([B], 10, False, include_chats=False),
        )

    for wuid, data in ((A, data_a), (B, data_b)):
        entry = data[wuid]
        got = _shown_in_entry(entry)
        assert got == expected[wuid], f"watch {wuid[-1]} got {got}, expected its own {expected[wuid]}"


async def test_a_responding_demo_watch_reports_its_fresh_fix_on_the_first_read(hass: HomeAssistant) -> None:
    """A demo watch that accepts the locate must report a newer fix on the very first read after it.

    The browser test times each refresh as "one 1s locate poll", so it relies on this. If the fix
    read after the locate could carry the same second as the `deviceList` read before it (the clock
    not having ticked over yet), the coordinator would see no newer fix and wait for the second,
    5s poll -- and the browser test would flake.
    """
    coordinator = await _set_up(hass)
    controller = coordinator.controller
    reads: list[str] = []
    load = controller.loadWatchLocation

    async def counting_load(wuid: str = "", with_ask: bool = True) -> dict[str, Any]:
        reads.append(wuid)
        return await load(wuid, with_ask=with_ask)

    frozen_clock = MagicMock(time=MagicMock(return_value=1_700_000_000.0))
    with (
        patch.object(demo, "time", frozen_clock),  # the whole refresh lands inside one second
        patch("custom_components.xplora_watch.coordinator.LOCATE_POLL_DELAYS", (0, 0)),
        patch.object(controller, "loadWatchLocation", counting_load),
    ):
        await coordinator.async_update_xplora_data([A])

    assert reads == [A], f"the coordinator read the fix {len(reads)} times: the first read after the locate was not newer"
