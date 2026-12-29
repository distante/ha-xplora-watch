"""Tests for XploraDataUpdateCoordinator.get_map() / openstreetmap() / opencagedata() / mapbox()."""

from __future__ import annotations

import re
from unittest.mock import MagicMock

import aiohttp
from homeassistant.const import CONF_COUNTRY_CODE, CONF_LANGUAGE, CONF_PASSWORD, CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import aiohttp_client
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.xplora_watch.const import (
    CONF_MAPS,
    CONF_MESSAGE,
    CONF_PHONENUMBER,
    CONF_REMOVE_MESSAGE,
    CONF_TIMEZONE,
    CONF_USERLANG,
    CONF_WATCHES,
    DOMAIN,
    MAPS,
)
from custom_components.xplora_watch.coordinator import XploraDataUpdateCoordinator
from tests.xplora_watch.fixtures.graphql_payloads import DEFAULT_WUID
from tests.xplora_watch.fixtures.rest_payloads import (
    MAPBOX_REVERSE_GEOCODE,
    OPENCAGEDATA_REVERSE_GEOCODE,
    OPENSTREETMAP_REVERSE_GEOCODE,
)


async def test_get_map_uses_openstreetmap_by_default(coordinator: XploraDataUpdateCoordinator) -> None:
    """With the default MAPS[0] option and lat/lng set, openstreetmap() is used."""
    location_name, licence = await coordinator.get_map(DEFAULT_WUID, 52.5200, 13.4050, None)

    assert location_name == OPENSTREETMAP_REVERSE_GEOCODE["display_name"]
    assert licence == OPENSTREETMAP_REVERSE_GEOCODE["licence"]


async def test_get_map_caches_unchanged_fix(coordinator: XploraDataUpdateCoordinator, monkeypatch) -> None:
    """An unchanged fix reuses the cached address (no second geocode); a real move re-geocodes."""
    calls = {"n": 0}

    async def fake_osm(lat: float, lng: float) -> tuple[str | None, str | None]:
        calls["n"] += 1
        return "Cached Place", "lic"

    # Patch the provider so we can count network hits without depending on the HTTP mock.
    monkeypatch.setattr(coordinator, "openstreetmap", fake_osm)

    await coordinator.get_map(DEFAULT_WUID, 52.5200, 13.4050, None)  # cache miss -> geocode
    # Same fix -> cache hit, NO geocode, and the cached address is returned.
    assert await coordinator.get_map(DEFAULT_WUID, 52.5200, 13.4050, None) == ("Cached Place", "lic")
    assert calls["n"] == 1

    # A genuine position change must re-geocode (exact-match cache, never a stale address).
    await coordinator.get_map(DEFAULT_WUID, 48.8566, 2.3522, None)
    assert calls["n"] == 2


async def test_get_map_cache_is_per_watch(coordinator: XploraDataUpdateCoordinator, monkeypatch) -> None:
    """The geocode cache is keyed per watch, so the same fix for a different wuid still geocodes."""
    calls = {"n": 0}

    async def fake_osm(lat: float, lng: float) -> tuple[str | None, str | None]:
        calls["n"] += 1
        return "Place", None

    monkeypatch.setattr(coordinator, "openstreetmap", fake_osm)

    await coordinator.get_map(DEFAULT_WUID, 52.5200, 13.4050, None)
    await coordinator.get_map("a-different-watch-uid", 52.5200, 13.4050, None)
    assert calls["n"] == 2


async def test_get_map_does_not_cache_failed_lookup(coordinator: XploraDataUpdateCoordinator, monkeypatch) -> None:
    """A lookup that resolves no address is not cached, so the next poll retries it (not pinned)."""
    calls = {"n": 0}

    async def fake_osm(lat: float, lng: float) -> tuple[str | None, str | None]:
        # Simulate an empty/failed provider response: no address resolved.
        calls["n"] += 1
        return None, None

    monkeypatch.setattr(coordinator, "openstreetmap", fake_osm)

    await coordinator.get_map(DEFAULT_WUID, 52.5200, 13.4050, None)  # miss -> geocode, no address -> uncached
    # Same fix, prior lookup failed -> retry, not a cache hit.
    assert await coordinator.get_map(DEFAULT_WUID, 52.5200, 13.4050, None) == (None, None)
    assert calls["n"] == 2


async def test_get_map_noop_when_lat_lng_none(coordinator: XploraDataUpdateCoordinator) -> None:
    """get_map() resolves nothing (and makes no request) when lat/lng are None."""
    assert await coordinator.get_map(DEFAULT_WUID, None, None, None) == (None, None)


async def test_get_map_uses_opencagedata_when_configured(hass: HomeAssistant, mock_geocoding_opencage) -> None:
    """With CONF_MAPS set to MAPS[1] and lat/lng set, opencagedata() is used."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Xplora®",
        unique_id="+491700000098",
        data={
            CONF_COUNTRY_CODE: "+49",
            CONF_PHONENUMBER: "+491700000098",
            CONF_PASSWORD: "secret",
            CONF_USERLANG: "en-GB",
            CONF_TIMEZONE: "Europe/Berlin",
            CONF_LANGUAGE: "en",
        },
        options={
            CONF_WATCHES: [DEFAULT_WUID],
            CONF_MAPS: MAPS[1],
            CONF_SCAN_INTERVAL: 0,
            CONF_MESSAGE: 10,
            CONF_REMOVE_MESSAGE: False,
        },
    )
    entry.add_to_hass(hass)

    coord = XploraDataUpdateCoordinator(hass, entry)
    await coord.init(session=aiohttp_client.async_get_clientsession(hass))
    location_name, licence = await coord.get_map(DEFAULT_WUID, 52.5200, 13.4050, None)

    assert location_name == OPENCAGEDATA_REVERSE_GEOCODE["results"][0]["formatted"]
    assert licence == OPENCAGEDATA_REVERSE_GEOCODE["licenses"][0]["url"]


async def test_openstreetmap_content_type_error_falls_back_to_mapbox(
    hass: HomeAssistant, mock_config_entry_phone: MockConfigEntry, mock_graphql
) -> None:
    """A non-JSON openstreetmap.org response raises ContentTypeError, triggering the mapbox() fallback.

    Note: this deliberately does NOT depend on the ``coordinator``/``mock_geocoding_openstreetmap``
    fixtures, since aioresponses matches routes in registration order (first match wins) and the
    shared fixture's valid-JSON openstreetmap route would otherwise shadow this test's broken one.
    """
    mock_graphql.get(
        re.compile(r"https://nominatim\.openstreetmap\.org/.*"),
        body="not json",
        content_type="text/plain",
        repeat=True,
    )
    mock_graphql.get(
        re.compile(r"https://api\.mapbox\.com/.*"),
        payload=MAPBOX_REVERSE_GEOCODE,
        repeat=True,
    )

    coord = XploraDataUpdateCoordinator(hass, mock_config_entry_phone)
    await coord.init(session=aiohttp_client.async_get_clientsession(hass))
    location_name, licence = await coord.get_map(DEFAULT_WUID, 52.5200, 13.4050, None)

    assert location_name == MAPBOX_REVERSE_GEOCODE["features"][0]["place_name"]
    assert licence == MAPBOX_REVERSE_GEOCODE["attribution"]


async def test_opencagedata_keeps_its_address_when_only_the_licence_call_fails(
    coordinator: XploraDataUpdateCoordinator, monkeypatch
) -> None:
    """OpenCage found the address but its licence call failed and mapbox found none: keep OpenCage's address."""

    class Geocoder:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def reverse_geocode_async(self, *args, **kwargs):
            return [{"formatted": "OpenCage street 1"}]

        async def licenses_async(self, *args):
            raise aiohttp.ContentTypeError(MagicMock(), ())

    async def mapbox_finds_nothing(lat, lng):
        return None, "mapbox attribution"

    monkeypatch.setattr("custom_components.xplora_watch.coordinator.OpenCageGeocodeUA", lambda key: Geocoder())
    monkeypatch.setattr(coordinator, "mapbox", mapbox_finds_nothing)

    assert await coordinator.opencagedata(52.52, 13.405) == ("OpenCage street 1", "mapbox attribution")
