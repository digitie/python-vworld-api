from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import pytest

from vworld import (
    ADMIN_CODE_PROP,
    ADMIN_LEVEL_PROP,
    ADMIN_NAME_PROP,
    VworldClient,
    debug_search,
)
from vworld.client import _read_env_file
from vworld.exceptions import (
    VworldAuthError,
    VworldNetworkError,
    VworldNoDataError,
    VworldSchemaDriftError,
    VworldServerError,
)

pytestmark = pytest.mark.live
T = TypeVar("T")


@pytest.fixture
async def live_client() -> VworldClient:
    local = _read_env_file(".env")
    api_key = (
        os.getenv("VWORLD_API_KEY")
        or os.getenv("VWORLD_KEY")
        or local.get("VWORLD_API_KEY")
        or local.get("VWORLD_KEY")
    )
    if not api_key:
        pytest.skip("VWORLD_API_KEY is required for live tests")
    domain = os.getenv("VWORLD_DOMAIN") or local.get("VWORLD_DOMAIN")
    async with VworldClient(
        api_key, domain=domain, timeout=20, max_retries=1, retry_backoff=0
    ) as client:
        yield client


def _status(payload: dict[str, Any]) -> str:
    response = payload.get("response")
    assert isinstance(response, dict)
    status = response.get("status")
    assert isinstance(status, str)
    return status


async def _live_call(
    call: Callable[[], Awaitable[T]],
    *,
    skip_auth_error: bool = False,
    skip_server_error: bool = False,
) -> T:
    last_error: Exception | None = None
    for attempt in range(5):
        try:
            return await call()
        except VworldSchemaDriftError:
            # 스키마 드리프트는 절대 재시도하거나 skip으로 숨기지 않는다.
            raise
        except (VworldAuthError, VworldNetworkError, VworldServerError) as exc:
            last_error = exc
            if attempt < 4:
                await asyncio.sleep(0.5)
    assert last_error is not None
    if skip_auth_error and isinstance(last_error, VworldAuthError):
        pytest.skip(f"live endpoint rejected the configured key: {last_error}")
    if skip_server_error and isinstance(last_error, VworldServerError):
        pytest.skip(f"live endpoint returned an OGC/server error: {last_error}")
    raise last_error


async def test_live_search_variants_and_no_data(live_client: VworldClient):
    road = await _live_call(
        lambda: live_client.search_address("성남시 분당구 판교로 242", category="road", size=1)
    )
    assert _status(road) == "OK"

    parcel = await _live_call(
        lambda: live_client.search_address("삼평동 624", category="parcel", size=1)
    )
    assert _status(parcel) == "OK"

    place = await _live_call(lambda: live_client.search_place("판교역", size=1))
    assert _status(place) == "OK"

    district = await _live_call(lambda: live_client.search_district("삼평동", size=1))
    assert _status(district) == "OK"

    road_name = await _live_call(lambda: live_client.search_road("판교로", size=1))
    assert _status(road_name) == "OK"

    with pytest.raises(VworldNoDataError):
        await live_client.search_place("존재하지않는초희귀지명XYZ987654321", size=1)


async def test_live_geocoder_and_data(live_client: VworldClient):
    geocoded = await _live_call(lambda: live_client.geocode("판교로 242", type="road"))
    assert _status(geocoded) == "OK"
    point = geocoded["response"]["result"]["point"]
    x, y = float(point["x"]), float(point["y"])

    reverse = await _live_call(lambda: live_client.reverse_geocode((x, y), type="both"))
    assert _status(reverse) == "OK"

    reverse_simple = await _live_call(
        lambda: live_client.reverse_geocode((x, y), type="road", simple=True, zipcode=False)
    )
    assert _status(reverse_simple) == "OK"

    async with VworldClient(
        live_client.api_key,
        domain="",
        timeout=20,
        max_retries=1,
        retry_backoff=0,
    ) as data_client:
        feature = await _live_call(
            lambda: data_client.get_data_feature(
                "LT_C_ADEMD_INFO",
                attr_filter="emd_cd:=:11650108",
                geometry=False,
                size=1,
            ),
            skip_auth_error=True,
        )
        assert _status(feature) == "OK"


async def test_live_pagination_and_debug_redaction(live_client: VworldClient):
    items = [
        item
        async for item in live_client.iter_search_items(
            "판교",
            "place",
            size=2,
            max_pages=1,
            max_items=2,
        )
    ]
    assert len(items) >= 1

    run = await debug_search(live_client, {"query": "판교역", "type": "place", "size": 1})
    assert run.error is None
    assert live_client.api_key is not None
    assert live_client.api_key not in str(run.request)
    assert live_client.api_key not in str(run.response)
    assert live_client.api_key not in str(run.input)


async def test_live_ogc_capabilities(live_client: VworldClient):
    wms = await _live_call(
        lambda: live_client.wms_get_capabilities(domain=""),
        skip_auth_error=True,
        skip_server_error=True,
    )
    assert "WMS_Capabilities" in wms.text

    wfs = await _live_call(
        lambda: live_client.wfs_get_capabilities(domain=""),
        skip_auth_error=True,
        skip_server_error=True,
    )
    assert "WFS_Capabilities" in wfs.text


async def test_live_images_and_tiles(live_client: VworldClient):
    legend = await _live_call(
        lambda: live_client.get_legend_graphic("lt_c_uq111", style="lt_c_uq111")
    )
    assert legend.content_type is not None
    assert "image" in legend.content_type.lower()
    assert len(legend.content) > 100

    static = await _live_call(
        lambda: live_client.static_map(center=(126.978271, 37.566643), zoom=16, size=(128, 128))
    )
    assert static.content_type is not None
    assert "image" in static.content_type.lower()
    assert len(static.content) > 100

    wmts_capabilities = await _live_call(lambda: live_client.get_wmts_capabilities())
    assert "Capabilities" in wmts_capabilities.text

    for layer in ("Base", "Satellite", "Hybrid"):
        tile = await _live_call(lambda layer=layer: live_client.get_wmts_tile(layer, 11, 793, 1746))
        assert tile.content_type is not None
        assert "image" in tile.content_type.lower()
        assert len(tile.content) > 100

    tms_resource = await _live_call(lambda: live_client.get_tms_resource())
    assert "TileMapService" in tms_resource.text


async def test_live_overseas_satellite_theme(live_client: VworldClient):
    tile = await _live_call(
        lambda: live_client.get_overseas_satellite_tile(
            "cities", 2025, "Oslo", 11, 1086, 596, endpoint="wmts"
        ),
        skip_auth_error=True,
    )
    assert tile.content_type is not None
    assert "image" in tile.content_type.lower()
    assert len(tile.content) > 100


async def test_live_admin_boundaries(live_client: VworldClient):
    async with VworldClient(
        live_client.api_key,
        domain="",
        timeout=20,
        max_retries=1,
        retry_backoff=0,
    ) as data_client:
        fc = await _live_call(
            lambda: data_client.get_admin_boundaries(
                "emd",
                source="data-api",
                codes=["11650108"],
                limit=5,
            ),
            skip_auth_error=True,
        )
        assert fc["type"] == "FeatureCollection"
        assert len(fc["features"]) >= 1
        props = fc["features"][0]["properties"]
        assert props[ADMIN_CODE_PROP] == "11650108"
        assert props[ADMIN_NAME_PROP]
        assert props[ADMIN_LEVEL_PROP] == "emd"
