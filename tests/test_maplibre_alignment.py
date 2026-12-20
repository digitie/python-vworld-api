"""maplibre-vworld-react PR #38 정렬 기능(해외 위성영상 테마 + Track B 행정경계) 테스트."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from vworld import (
    ADMIN_BOUNDARY_DATASETS,
    ADMIN_CODE_PROP,
    ADMIN_FULL_NAME_PROP,
    ADMIN_LEVEL_PROP,
    ADMIN_NAME_PROP,
    VWORLD_OVERSEAS_SATELLITE_MAX_ZOOM,
    VworldClient,
    normalize_admin_feature_collection,
    overseas_satellite_tile_url_template,
    resolve_admin_level_for_zoom,
    sanitize_admin_codes,
)
from vworld.exceptions import VworldAuthError, VworldInvalidParameterError, VworldServerError

BASE = "https://api.vworld.kr"


def test_overseas_satellite_max_zoom_constant():
    assert VWORLD_OVERSEAS_SATELLITE_MAX_ZOOM == {"cities": 18, "disaster": 16}


def test_overseas_satellite_url_template_wmts_and_ogc_tiles():
    wmts = overseas_satellite_tile_url_template(
        "my-key", category="cities", year=2025, city="Oslo"
    )
    assert wmts == (
        "https://api.vworld.kr/req/wmts/1.0.0/my-key/Satellite/themes/"
        "cities/2025/Oslo/{z}/{x}/{y}.png"
    )

    ogc = overseas_satellite_tile_url_template(
        "my-key",
        category="disaster",
        year=2024,
        city="Noto",
        format="jpeg",
        endpoint="ogc-tiles",
        domain="example.com",
    )
    assert ogc.startswith(
        "https://api.vworld.kr/ogc/tiles/collections/disaster_2024_Noto/tiles/WebMercatorQuad/{z}/{y}/{x}?"
    )
    query = parse_qs(urlparse(ogc).query)
    assert query["f"] == ["image/jpeg"]
    assert query["key"] == ["my-key"]
    assert query["domain"] == ["example.com"]


async def test_client_overseas_satellite_tile_wmts_and_ogc_tiles(
    client: VworldClient, http_mock: Any
):
    wmts_url = (
        "https://api.vworld.kr/req/wmts/1.0.0/test-key/Satellite/themes/"
        "cities/2025/Oslo/11/1086/596.png"
    )
    assert client.overseas_satellite_tile_url("cities", 2025, "Oslo", 11, 1086, 596) == wmts_url
    http_mock.add("GET", wmts_url, body=b"\x89PNGtile", content_type="image/png")
    resp = await client.get_overseas_satellite_tile("cities", 2025, "Oslo", 11, 1086, 596)
    assert resp.content == b"\x89PNGtile"

    ogc_url = (
        "https://api.vworld.kr/ogc/tiles/collections/cities_2025_Oslo/"
        "tiles/WebMercatorQuad/11/596/1086"
    )
    built_ogc = client.overseas_satellite_tile_url(
        "cities", 2025, "Oslo", 11, 1086, 596, endpoint="ogc-tiles", domain="app.example"
    )
    assert built_ogc.startswith(ogc_url + "?")
    http_mock.add("GET", ogc_url, body=b"\x89PNGogc", content_type="image/png")
    ogc_resp = await client.get_overseas_satellite_tile(
        "cities", 2025, "Oslo", 11, 1086, 596, endpoint="ogc-tiles", domain="app.example"
    )
    assert ogc_resp.content == b"\x89PNGogc"
    sent_query = parse_qs(urlparse(str(http_mock.calls[1].request.url)).query)
    assert sent_query["f"] == ["image/png"]
    assert sent_query["key"] == ["test-key"]
    assert sent_query["domain"] == ["app.example"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"category": "other", "year": 2025, "city": "Oslo", "z": 11, "x": 1, "y": 1},
        {"category": "cities", "year": "..", "city": "Oslo", "z": 11, "x": 1, "y": 1},
        {"category": "cities", "year": 2025, "city": "Oslo/bad", "z": 11, "x": 1, "y": 1},
        {"category": "cities", "year": 2025, "city": r"Oslo\bad", "z": 11, "x": 1, "y": 1},
        {"category": "cities", "year": 2025, "city": "Oslo", "z": 19, "x": 1, "y": 1},
        {"category": "disaster", "year": 2024, "city": "Noto", "z": 17, "x": 1, "y": 1},
        {
            "category": "cities",
            "year": 2025,
            "city": "Oslo",
            "z": 11,
            "x": 1,
            "y": 1,
            "format": "gif",
        },
        {
            "category": "cities",
            "year": 2025,
            "city": "Oslo",
            "z": 11,
            "x": 1,
            "y": 1,
            "endpoint": "tms",
        },
    ],
)
def test_overseas_satellite_validation(client: VworldClient, kwargs: dict[str, Any]):
    with pytest.raises(VworldInvalidParameterError):
        client.overseas_satellite_tile_url(**kwargs)


def test_admin_boundary_metadata_and_zoom_resolution():
    assert set(ADMIN_BOUNDARY_DATASETS.keys()) == {"sido", "sigg", "emd", "ri"}
    assert ADMIN_BOUNDARY_DATASETS["sido"].ogc_collection == "lt_c_adsido"
    assert ADMIN_BOUNDARY_DATASETS["sido"].data_api_id == "LT_C_ADSIDO_INFO"
    assert ADMIN_BOUNDARY_DATASETS["sigg"].code_field == "sig_cd"
    assert ADMIN_BOUNDARY_DATASETS["emd"].name_field == "emd_kor_nm"
    assert ADMIN_BOUNDARY_DATASETS["ri"].full_name_field == "full_nm"

    assert resolve_admin_level_for_zoom(float("nan")) == "sido"
    assert resolve_admin_level_for_zoom(9.9) == "sido"
    assert resolve_admin_level_for_zoom(10) == "sigg"
    assert resolve_admin_level_for_zoom(12.9) == "sigg"
    assert resolve_admin_level_for_zoom(13) == "emd"
    assert resolve_admin_level_for_zoom(15.9) == "emd"
    assert resolve_admin_level_for_zoom(16) == "ri"


def test_sanitize_admin_codes_blocks_injection():
    dirty = ["11680", " 11650 ", "11680' OR '1'='1", "abc;DROP", "A_1-2", ""]
    assert sanitize_admin_codes(dirty) == ["11680", "11650", "A_1-2"]
    assert sanitize_admin_codes(None) == []


def test_normalize_admin_feature_collection_ogc_data_api_and_errors():
    ogc_raw = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": "lt_c_adsigg.1",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[127.0, 37.5], [127.1, 37.5], [127.1, 37.6], [127.0, 37.5]]],
                },
                "properties": {
                    "sig_cd": "11680",
                    "sig_kor_nm": "강남구",
                    "full_nm": "서울특별시 강남구",
                },
            },
            {
                "type": "Feature",
                "id": "point-ignored",
                "geometry": {"type": "Point", "coordinates": [127.0, 37.5]},
                "properties": {"sig_cd": "99999"},
            },
        ],
    }
    fc = normalize_admin_feature_collection(ogc_raw, "sigg")
    assert fc["type"] == "FeatureCollection"
    assert len(fc["features"]) == 1
    props = fc["features"][0]["properties"]
    assert props[ADMIN_CODE_PROP] == "11680"
    assert props[ADMIN_NAME_PROP] == "강남구"
    assert props[ADMIN_FULL_NAME_PROP] == "서울특별시 강남구"
    assert props[ADMIN_LEVEL_PROP] == "sigg"

    not_found = normalize_admin_feature_collection({"response": {"status": "NOT_FOUND"}}, "emd")
    assert not_found == {"type": "FeatureCollection", "features": []}

    with pytest.raises(VworldAuthError):
        normalize_admin_feature_collection(
            {"response": {"status": "ERROR", "error": {"code": "INVALID_KEY", "text": "bad"}}},
            "sido",
        )
    with pytest.raises(VworldServerError):
        normalize_admin_feature_collection(
            {"code": "BadRequest", "status": 400, "detail": "invalid filter"},
            "sido",
        )


async def test_client_get_admin_boundaries_ogc_and_data_api(client: VworldClient, http_mock: Any):
    ogc_endpoint = BASE + "/ogc/features/collections/lt_c_adsigg/items"
    http_mock.add(
        "GET",
        ogc_endpoint,
        json={
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "MultiPolygon",
                        "coordinates": [
                            [[[127.0, 37.4], [127.1, 37.4], [127.1, 37.5], [127.0, 37.4]]]
                        ],
                    },
                    "properties": {
                        "sig_cd": "11680",
                        "sig_kor_nm": "강남구",
                        "full_nm": "서울특별시 강남구",
                    },
                }
            ],
        },
    )
    ogc_fc = await client.get_admin_boundaries(
        "sigg",
        source="ogc",
        bbox=(126.9, 37.4, 127.2, 37.6),
        codes=["11680", "bad'code"],
        limit=50,
        page=2,
    )
    assert len(ogc_fc["features"]) == 1
    assert ogc_fc["features"][0]["properties"][ADMIN_CODE_PROP] == "11680"
    ogc_query = parse_qs(urlparse(str(http_mock.calls[0].request.url)).query)
    assert ogc_query["filter"] == ["sig_cd='11680'"]
    assert ogc_query["filter-lang"] == ["cql2-text"]
    assert ogc_query["startIndex"] == ["50"]

    http_mock.add(
        "GET",
        BASE + "/req/data",
        json={"response": {"status": "NOT_FOUND"}},
    )
    empty_fc = await client.get_admin_boundaries(
        "emd",
        source="data-api",
        codes=["11650108", "11680101"],
    )
    assert empty_fc == {"type": "FeatureCollection", "features": []}
    data_query = parse_qs(urlparse(str(http_mock.calls[1].request.url)).query)
    assert data_query["data"] == ["LT_C_ADEMD_INFO"]
    assert data_query["attrFilter"] == ["emd_cd:in:11650108,11680101"]


@pytest.mark.parametrize("source", ["ogc", "data-api"])
async def test_invalid_boundary_selection_never_fetches_all(client, http_mock, source):
    for codes in (["bad'code", " "], "11110", "", b"", b"11110", [None], [True]):
        with pytest.raises(VworldInvalidParameterError):
            client.admin_boundary_url("sigg", source=source, codes=codes)
        with pytest.raises(VworldInvalidParameterError):
            await client.get_admin_boundaries("sigg", source=source, codes=codes)
    assert client.admin_boundary_url("sigg", source=source, codes=[]) == (
        client.admin_boundary_url("sigg", source=source)
    )
    assert http_mock.calls == []
    # 숫자는 문자열로 강제 변환하지 않으며 유효한 코드의 앞자리 0은 보존한다.
    mixed = client.admin_boundary_url("sigg", source=source, codes=["00110", 11140, "11110"])
    expected = client.admin_boundary_url("sigg", source=source, codes=["00110", "11110"])
    assert mixed == expected
    assert "00110" in mixed and "11140" not in mixed
