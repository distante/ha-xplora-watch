"""Tests for XploraDataUpdateCoordinator.message_data()."""

from __future__ import annotations

from custom_components.xplora_watch.const import SENSOR_MESSAGE
from custom_components.xplora_watch.coordinator import XploraDataUpdateCoordinator
from tests.xplora_watch.fixtures.graphql_payloads import DEFAULT_WUID


async def test_message_data_returns_raw_chats(coordinator: XploraDataUpdateCoordinator) -> None:
    """message_data() returns the raw chats dict matching the Chats operationName fixture."""
    res_chats = await coordinator.message_data(DEFAULT_WUID, message_limit=10, remove_message=False)

    assert res_chats == {"list": []}


async def test_message_data_keeps_the_watch_values_and_other_wuids(
    coordinator: XploraDataUpdateCoordinator,
) -> None:
    """message_data() adds the chats to the watch's CURRENT entry; its other values and other watches stay.

    Replacing the entry with only `{message: chats}` left the watch without battery, steps,
    position etc. until the read_message service wrote back, and any publish in that window (an
    overlapping refresh of another watch) showed the watch as unknown.
    """
    coordinator.data = {
        DEFAULT_WUID: {"battery": 80, "isOnline": True},
        "other-wuid": {"battery": 50},
    }

    await coordinator.message_data(DEFAULT_WUID, message_limit=10, remove_message=False)

    assert coordinator.data["other-wuid"] == {"battery": 50}
    assert coordinator.data[DEFAULT_WUID] == {"battery": 80, "isOnline": True, SENSOR_MESSAGE: {"list": []}}, (
        "reading messages dropped the watch's other values"
    )
