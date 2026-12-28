"""Two overlapping refreshes must never mix up watches, and must not wait for each other.

The request coalescer (`test_inflight_coalescing.py`) only merges calls with the SAME signature.
Calls with different signatures -- a scheduled poll racing a `see` for one watch, or two cards
refreshing different watches -- run as separate, overlapping tasks, by design. Each watch's refresh
therefore has to keep its values to itself: if any of them were parked on the shared coordinator
across a network wait, the other refresh would overwrite them and one watch would show the other's
steps, IMEI, position or address (seen on a real two-watch account: both watches reporting the same
step count).

The fix keeps per-watch values local to each watch's refresh rather than serializing refreshes with
a lock: a lock would make overlapping on-demand refreshes queue for ~6s per watch each (the locate
poll), long enough to trip the card's refresh watchdog. The second test guards that.
"""

from __future__ import annotations

import asyncio
from typing import Any

from custom_components.xplora_watch.coordinator import XploraDataUpdateCoordinator

WUID_A = "watch-id-aaaaaaaaaaaaaaaaaaaaaa"
WUID_B = "watch-id-bbbbbbbbbbbbbbbbbbbbbb"


def _device(
    *,
    steps: int,
    imei: str,
    lat: float,
    lng: float,
    poi: str,
    battery: int,
    model: str,
    os_version: str,
    xcoin: int,
    unread: int,
    alarms: list[dict[str, Any]],
    silents: list[dict[str, Any]],
) -> dict[str, Any]:
    """A `deviceList`-shaped status dict, as `controller.getDevice` returns it."""
    return {
        "lat": lat,
        "lng": lng,
        "poi": poi,
        "rad": 10,
        "tm": 1700000000,
        "watch_battery": battery,
        "watch_charging": False,
        "isInSafeZone": True,
        "unreadChatMessageCount": unread,
        "getWatchOnlineStatus": "ONLINE",
        "getWatchUserSteps": {"day": steps},
        "getWatchUserXCoins": xcoin,
        "getWatchAlarm": alarms,
        "getSilentTime": silents,
        "getWatches": {"imei": imei, "osVersion": os_version, "model": model},
    }


DEVICES = {
    # Every value differs between the two watches (the mix-up on a real account hit steps, XCoins,
    # unread count, silent times and IMEI), so no mix-up can pass as correct.
    WUID_A: _device(
        steps=1302,
        imei="111111111111111",
        lat=52.52,
        lng=13.405,
        poi="School",
        battery=80,
        model="X6",
        os_version="1.0",
        xcoin=1440,
        unread=0,
        alarms=[{"id": "alarm-a"}],
        silents=[{"id": "silent-a1"}, {"id": "silent-a2"}],
    ),
    WUID_B: _device(
        steps=2581,
        imei="222222222222222",
        lat=48.137,
        lng=11.575,
        poi="Park",
        battery=25,
        model="X5",
        os_version="2.0",
        xcoin=1849,
        unread=4,
        alarms=[],
        silents=[{"id": "silent-b1"}],
    ),
}
ADDRESSES = {WUID_A: "Address A", WUID_B: "Address B"}


def _wire_fake_controller(
    coord: XploraDataUpdateCoordinator, a_paused: asyncio.Event, release_a: asyncio.Event, park: str = WUID_A
) -> None:
    """Serve each watch its own status; park one watch (A by default) inside its locate request until released."""
    devices = {wuid: dict(dev) for wuid, dev in DEVICES.items()}
    coord.controller.getDevice = lambda wuid: devices[wuid]  # type: ignore[method-assign]

    async def ask_watch_locate(wuid: str) -> bool:
        if wuid == park:
            a_paused.set()
            await release_a.wait()
        else:
            await asyncio.sleep(0)
        return False  # not reachable -> a single WatchLastLocate read, no locate-poll sleeps

    async def load_watch_location(wuid: str, with_ask: bool = True) -> dict[str, Any]:
        return {}  # no fresher fix to overlay

    coord.controller.askWatchLocate = ask_watch_locate  # type: ignore[method-assign]
    coord.controller.loadWatchLocation = load_watch_location  # type: ignore[method-assign]
    # Known fixes -> geocode cache hits, so each watch's address is distinct and no request is made.
    for wuid, dev in DEVICES.items():
        coord._geocode_cache[wuid] = (dev["lat"], dev["lng"], ADDRESSES[wuid], "licence")


async def test_overlapping_refreshes_keep_each_watch_own_values(coordinator: XploraDataUpdateCoordinator) -> None:
    """Watch B's refresh running while watch A's is mid-flight must not leak into A's values."""
    coord = coordinator
    a_paused, release_a = asyncio.Event(), asyncio.Event()
    _wire_fake_controller(coord, a_paused, release_a)

    task_a = asyncio.create_task(coord.data_loop([WUID_A], 10, False, include_chats=False))
    await a_paused.wait()
    data_b = await coord.data_loop([WUID_B], 10, False, include_chats=False)
    release_a.set()
    data_a = await task_a

    for wuid, data in ((WUID_A, data_a), (WUID_B, data_b)):
        entry, dev = data[wuid], DEVICES[wuid]
        got = (
            entry["step_day"],
            entry["xcoin"],
            entry["unreadMsg"],
            entry["alarm"],
            entry["silent"],
            entry["imei"],
            entry["lat"],
            entry["lng"],
            entry["poi"],
            entry["battery"],
        )
        want = (
            dev["getWatchUserSteps"]["day"],
            dev["getWatchUserXCoins"],
            dev["unreadChatMessageCount"],
            dev["getWatchAlarm"],
            dev["getSilentTime"],
            dev["getWatches"]["imei"],
            dev["lat"],
            dev["lng"],
            dev["poi"],
            dev["watch_battery"],
        )
        assert got == want, f"watch {wuid[-3:]} got {got}, expected its own {want} -- the refreshes mixed watches"
        assert (entry["model"], entry["os_version"], entry["watch_id"]) == (
            dev["getWatches"]["model"],
            dev["getWatches"]["osVersion"],
            wuid,
        )
        assert entry["location_name"] == ADDRESSES[wuid]


async def test_different_refreshes_run_side_by_side(coordinator: XploraDataUpdateCoordinator) -> None:
    """A refresh for watch B must not queue behind a still-running refresh for watch A.

    Guards against "fixing" the mix-up with a lock: that would stack the ~6s locate poll of every
    overlapping on-demand refresh (two per watch when a card refreshes on render) and trip the
    card's 30s refresh watchdog.
    """
    coord = coordinator
    a_paused, release_a = asyncio.Event(), asyncio.Event()
    _wire_fake_controller(coord, a_paused, release_a)

    async def set_devices(wuids: list[str] | None = None, functions: Any = None) -> list[str]:
        return list(wuids or [])

    coord.controller.setDevices = set_devices  # type: ignore[method-assign]

    task_a = asyncio.create_task(coord.async_update_xplora_data([WUID_A]))
    await a_paused.wait()
    task_b = asyncio.create_task(coord.async_update_xplora_data([WUID_B]))
    try:
        done, _ = await asyncio.wait({task_b}, timeout=2)
        assert task_b in done, "watch B's refresh waited for watch A's -- refreshes are being serialized"
        assert coord.data[WUID_B]["step_day"] == DEVICES[WUID_B]["getWatchUserSteps"]["day"]
    finally:
        release_a.set()
        await asyncio.gather(task_a, task_b, return_exceptions=True)
    assert coord.data[WUID_A]["step_day"] == DEVICES[WUID_A]["getWatchUserSteps"]["day"]


async def test_a_refresh_finishing_last_does_not_undo_another_watchs_update(coordinator: XploraDataUpdateCoordinator) -> None:
    """Watch A's fresh result must survive watch B's overlapping refresh finishing after it.

    Each refresh used to copy all of `coordinator.data` when it started and write that whole copy
    back when it finished, so the refresh that finished last restored its stale copy of the OTHER
    watch -- that watch's fresh update was lost (and its last-update time went backwards).
    """
    coord = coordinator
    b_paused, release_b = asyncio.Event(), asyncio.Event()
    _wire_fake_controller(coord, b_paused, release_b, park=WUID_B)

    async def set_devices(wuids: list[str] | None = None, functions: Any = None) -> list[str]:
        return list(wuids or [])

    coord.controller.setDevices = set_devices  # type: ignore[method-assign]
    # Both watches already show older values from a previous refresh.
    coord.data = {WUID_A: {"step_day": 1}, WUID_B: {"step_day": 2}}

    task_b = asyncio.create_task(coord.async_update_xplora_data([WUID_B]))
    await b_paused.wait()  # B has started (and taken its copy) and is waiting on the network
    await coord.async_update_xplora_data([WUID_A])  # A starts after B and finishes first
    assert coord.data[WUID_A]["step_day"] == DEVICES[WUID_A]["getWatchUserSteps"]["day"]
    release_b.set()
    await task_b

    assert coord.data[WUID_A]["step_day"] == DEVICES[WUID_A]["getWatchUserSteps"]["day"], (
        "watch B's refresh finished last and put back its stale copy of watch A"
    )
    assert coord.data[WUID_B]["step_day"] == DEVICES[WUID_B]["getWatchUserSteps"]["day"]


# Per-watch values the coordinator used to keep as its own fields before every refresh kept them
# local. Each one shared between watches is exactly how one watch came to show another's values.
# (`_step_day` / `_xcoin` were only type annotations, never real attributes, so they are not listed.)
_PER_WATCH_FIELDS = (
    "location_name", "licence", "lat", "lng", "poi", "location_accuracy", "locate_type", "last_track_time",
    "unread_msg", "battery", "is_charging", "is_safezone", "safe_zone_label", "is_online", "device",
    "alarm", "silent", "imei", "watch_id", "os_version", "model", "entity_picture",
)  # fmt: skip


def test_the_coordinator_has_no_per_watch_fields(coordinator: XploraDataUpdateCoordinator) -> None:
    """Nothing may read a per-watch value off the coordinator: it would be one watch's, or a default.

    A leftover class default (e.g. `os_version = "n/a"`) would make such a read quietly return a
    made-up value instead of failing, so the fields must not exist at all.
    """
    leftovers = [name for name in _PER_WATCH_FIELDS if hasattr(coordinator, name)]
    assert leftovers == [], f"the coordinator still has per-watch fields: {leftovers}"
