"""Adversarial Review 1 & 2 보안·계약·엣지케이스 회귀 테스트."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from vworld import (
    AsyncTokenBucket,
    BBox,
    LatLon,
    LonLat,
    VworldClient,
    debug_get_data_feature,
    debug_reverse_geocode,
    debug_search,
    iter_pages,
    make_cache_key,
    redact_credentials_in_text,
    request_params_from_url,
    run_debug_function,
)
from vworld._params import bbox, point
from vworld.exceptions import (
    VworldError,
    VworldInvalidParameterError,
    VworldNetworkError,
    VworldNoDataError,
)

BASE = "https://api.vworld.kr"


@pytest.mark.parametrize(
    "bad_path",
    [
        "https://evil.example/steal",
        "http://evil.example/steal",
        "//evil.example/steal",
        r"\evil.example\steal",
        "",
        "   ",
    ],
)
def test_build_rest_url_blocks_cross_origin_and_bad_paths(client: VworldClient, bad_path: str):
    with pytest.raises(VworldInvalidParameterError):
        client.build_rest_url(bad_path, {"service": "search"})


def test_build_rest_url_merges_existing_query_without_double_question_mark(client: VworldClient):
    url = client.build_rest_url("/req/search?foo=1", {"service": "search"})
    assert url.count("?") == 1
    assert "foo=1&" in url
    assert "service=search" in url
    assert "key=test-key" in url


@pytest.mark.parametrize(
    "bad_args",
    [
        ("..", 2025, "Oslo"),
        (".", 2025, "Oslo"),
        ("cities", "..", "Oslo"),
        ("cities", 2025, ".."),
        ("cities", 2025, "Oslo/../../secret"),
        ("cities", 2025, r"Oslo\evil"),
        ("", 2025, "Oslo"),
        ("cities", 2025, "   "),
    ],
)
def test_theme_tile_urls_block_path_traversal(
    client: VworldClient, bad_args: tuple[str, int | str, str]
):
    category, year, city = bad_args
    with pytest.raises(VworldInvalidParameterError):
        client.wmts_theme_tile_url(category, year, city, 11, 1086, 596)
    with pytest.raises(VworldInvalidParameterError):
        client.tms_theme_tile_url(category, year, city, 11, 1086, 596)


async def test_jsonp_callback_unwraps_valid_response(client: VworldClient, http_mock: Any):
    jsonp_body = (
        'myCb({"response":{"status":"OK","result":{"point":{"x":"127.1","y":"37.4"},'
        '"crs":"EPSG:4326"}}});'
    )
    http_mock.add(
        "GET", BASE + "/req/address", body=jsonp_body, content_type="application/javascript"
    )

    payload = await client.geocode("판교로 242", callback="myCb")

    assert payload["response"]["status"] == "OK"
    assert payload["response"]["result"]["point"]["x"] == "127.1"


async def test_binary_image_response_does_not_decode_text():
    class _NoTextImageResponse:
        status_code = 200
        content = b"\x89PNG\r\n\x1a\n" + b"\x00\xff" * 64

        def __init__(self) -> None:
            self.headers = {"Content-Type": "image/png"}

        @property
        def text(self) -> str:
            raise AssertionError("binary image response must not decode .text")

    class _Session:
        async def get(self, url: str, params: Any = None, timeout: Any = None) -> Any:
            return _NoTextImageResponse()

    async with VworldClient("test-key", session=_Session()) as client:
        resp = await client.get_wmts_tile("Base", 11, 793, 1746)
    assert resp.content.startswith(b"\x89PNG")


async def test_too_many_redirects_fails_fast_without_retry():
    attempts = 0

    class _RedirectLoopSession:
        async def get(self, url: str, params: Any = None, timeout: Any = None) -> Any:
            nonlocal attempts
            attempts += 1
            raise httpx.TooManyRedirects("Exceeded maximum allowed redirects")

    async with VworldClient(
        "test-key",
        session=_RedirectLoopSession(),
        max_retries=3,
        retry_backoff=0,
    ) as client:
        with pytest.raises(VworldNetworkError, match="redirects"):
            await client.search_place("판교")

    assert attempts == 1


async def test_iter_pages_stops_on_non_monotonic_page_and_no_data():
    calls: list[int] = []

    async def stuck_fetch(page_no: int) -> dict[str, Any]:
        calls.append(page_no)
        return {
            "response": {
                "status": "OK",
                "record": {"total": "10", "current": "1"},
                "page": {"total": "5", "current": "1", "size": "1"},
                "result": {"items": [{"id": "a"}]},
            }
        }

    pages = [p async for p in iter_pages(stuck_fetch, start_page=2, max_pages=10)]
    assert calls == [2]
    assert len(pages) == 1

    not_found_calls: list[int] = []

    async def shrink_fetch(page_no: int) -> dict[str, Any]:
        not_found_calls.append(page_no)
        if page_no == 1:
            return {
                "response": {
                    "status": "OK",
                    "record": {"total": "2", "current": "1"},
                    "page": {"total": "2", "current": "1", "size": "1"},
                    "result": {"items": [{"id": "a"}]},
                }
            }
        raise VworldNoDataError("VWorld returned NOT_FOUND")

    shrunk_pages = [p async for p in iter_pages(shrink_fetch)]
    assert not_found_calls == [1, 2]
    assert len(shrunk_pages) == 1


async def test_latlon_helpers_validate_wgs84_ranges(client: VworldClient):
    with pytest.raises(VworldInvalidParameterError):
        await client.reverse_geocode_latlon(127.1, 37.4)
    with pytest.raises(VworldInvalidParameterError):
        await client.static_map_latlon(95.0, 127.1, zoom=12, size=(100, 100))
    with pytest.raises(VworldInvalidParameterError):
        client.static_map_latlon_url(37.4, 200.0, zoom=12, size=(100, 100))


def test_params_and_models_reject_bool_bad_strings_and_inverted_bbox():
    with pytest.raises(VworldInvalidParameterError):
        LatLon(True, 127.0)  # type: ignore[arg-type]
    with pytest.raises(VworldInvalidParameterError):
        point((True, 37.0))
    with pytest.raises(VworldInvalidParameterError):
        point(("bad", 37.0))  # type: ignore[arg-type]
    with pytest.raises(VworldInvalidParameterError):
        bbox((128.0, 37.0, 127.0, 38.0))
    with pytest.raises(VworldInvalidParameterError):
        bbox("128,37,127,38")
    with pytest.raises(VworldInvalidParameterError):
        bbox("not,a,valid,bbox")


def test_validation_exceptions_are_both_vworld_error_and_value_error():
    assert issubclass(VworldInvalidParameterError, VworldError)
    assert issubclass(VworldInvalidParameterError, ValueError)
    with pytest.raises(VworldError):
        AsyncTokenBucket(0)
    with pytest.raises(ValueError):
        AsyncTokenBucket(0)
    with pytest.raises(VworldError):
        VworldClient("k", schema_drift="invalid")  # type: ignore[arg-type]


async def test_run_debug_function_raises_vworld_and_value_error(client: VworldClient):
    with pytest.raises(VworldInvalidParameterError):
        await run_debug_function(client, "nonexistent", {})


def test_make_cache_key_supports_pydantic_models_and_sets():
    k1 = make_cache_key(
        "/req/search",
        {"pt": LatLon(37.4, 127.1), "bbox": BBox(126.9, 37.4, 127.2, 37.6), "tags": {"b", "a"}},
    )
    k2 = make_cache_key(
        "/req/search",
        {
            "pt": LatLon(37.4, 127.1),
            "bbox": BBox(126.9, 37.4, 127.2, 37.6),
            "tags": frozenset(["a", "b"]),
        },
    )
    assert k1 == k2
    assert make_cache_key("/req/address", {"pt": LonLat(127.1, 37.4)}).startswith("vworld:v1:")


def test_request_params_from_url_preserves_duplicate_keys():
    url = (
        "https://api.vworld.kr/req/image?service=image&key=secret"
        "&marker=point:127 37|image:a&marker=point:128 38|image:b"
    )
    params = request_params_from_url(url)
    assert "key" not in params
    assert params["service"] == "image"
    assert params["marker"] == ["point:127 37|image:a", "point:128 38|image:b"]


def test_env_file_handles_utf8_bom_and_export_syntax(tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_bytes(
        b'\xef\xbb\xbfexport VWORLD_API_KEY="bom-secret-key"\nexport VWORLD_DOMAIN=example.com\n'
    )
    client = VworldClient.from_env_file(env_file)
    assert client.api_key == "bom-secret-key"
    assert client.domain == "example.com"


async def test_debug_redacts_input_headers_cookies_and_accepts_structured_inputs():
    class _FakeRequest:
        url = "https://api.vworld.kr/req/search?service=search&key=super-secret-123"

        def __init__(self) -> None:
            self.headers = {
                "Authorization": "Bearer super-secret-123",
                "Cookie": "JSESSIONID=abc123",
                "Referer": "https://api.vworld.kr/req/search?key=super-secret-123",
            }

    class _FakeResponse:
        status_code = 200

        def __init__(self) -> None:
            self.request = _FakeRequest()
            self.headers = {
                "Content-Type": "application/json",
                "Set-Cookie": "sid=xyz789; HttpOnly",
                "Location": "https://api.vworld.kr/req/wmts/1.0.0/super-secret-123/Base/11/1/2.png",
            }

        def json(self) -> dict[str, Any]:
            return {
                "response": {
                    "status": "OK",
                    "result": {
                        "items": [
                            {
                                "id": "1",
                                "title": "판교",
                                "category": "건물",
                                "address": {"road": "판교로", "parcel": "삼평동"},
                                "point": {"x": "127.1", "y": "37.4"},
                            }
                        ]
                    },
                }
            }

    class _Session:
        async def get(self, url: str, params: Any = None, timeout: Any = None) -> Any:
            return _FakeResponse()

    async with VworldClient("super-secret-123", session=_Session()) as client:
        run = await debug_search(
            client,
            {
                "query": "판교",
                "type": "place",
                "size": 10.0,
                "bbox": (127.0, 37.3, 127.2, 37.5),
                "api_key": "super-secret-123",
                "note": "leak super-secret-123 here",
            },
        )
        assert "api_key" not in run.input
        assert "super-secret-123" not in str(run.input)
        assert "super-secret-123" not in str(run.request)
        assert "super-secret-123" not in str(run.response)
        assert run.request["headers"]["Cookie"] == "***"
        assert run.response["headers"]["Set-Cookie"] == "***"
        assert "***" in run.request["headers"]["Referer"]
        assert "***" in run.response["headers"]["Location"]


async def test_debug_accepts_structured_point_and_columns(client: VworldClient, http_mock: Any):
    http_mock.add(
        "GET",
        BASE + "/req/address",
        json={
            "response": {
                "status": "OK",
                "result": [
                    {
                        "type": "road",
                        "text": "경기도 성남시",
                        "zipcode": "13487",
                        "structure": {
                            "level0": "대한민국",
                            "level1": "경기도",
                            "level2": "성남시",
                            "level3": "",
                            "level4L": "판교로",
                            "level4LC": "1",
                            "level4A": "삼평동",
                            "level4AC": "2",
                            "level5": "242",
                            "detail": "",
                        },
                    }
                ],
            }
        },
    )
    run = await debug_reverse_geocode(client, {"point": LatLon(37.4, 127.1)})
    assert run.error is None

    http_mock.add(
        "GET",
        BASE + "/req/data",
        json={
            "response": {
                "status": "OK",
                "result": {
                    "featureCollection": {
                        "features": [
                            {
                                "type": "Feature",
                                "id": "1",
                                "geometry": {"type": "Point", "coordinates": [127.1, 37.4]},
                                "properties": {"emd_cd": "11650108"},
                            }
                        ]
                    }
                },
            }
        },
    )
    data_run = await debug_get_data_feature(
        client,
        {
            "data": "LT_C_ADEMD_INFO",
            "attr_filter": ["emd_cd:=:11650108"],
            "columns": ["emd_cd", "emd_kor_nm"],
            "size": "5.0",
        },
    )
    assert data_run.error is None


async def test_whitespace_and_empty_ogc_params_rejected(client: VworldClient):
    with pytest.raises(VworldInvalidParameterError):
        await client.search_place("   ")
    with pytest.raises(VworldInvalidParameterError):
        await client.geocode("   ")
    with pytest.raises(VworldInvalidParameterError):
        await client.get_data_feature("   ")
    with pytest.raises(VworldInvalidParameterError):
        await client.get_data_feature_type("   ")
    with pytest.raises(VworldInvalidParameterError):
        client.legend_graphic_url("   ")
    with pytest.raises(VworldInvalidParameterError):
        client.wms_get_map_url(layers="   ", bbox=(1, 2, 3, 4), width=100, height=100)
    with pytest.raises(VworldInvalidParameterError):
        await client.wfs_describe_feature_type("   ")
    with pytest.raises(VworldInvalidParameterError):
        await client.wfs_get_feature("")


def test_redact_credentials_covers_all_aliases_and_vector_paths():
    sample = (
        "url='https://api.vworld.kr/req/search?apikey=S1&api-key=S2&auth-key=S3&service-key=S4' "
        "(https://api.vworld.kr/req/wmts/vector/getTile/S5/1/2/3.pbf) "
        "[https://api.vworld.kr/req/wmts/vector/getStyle/S6/style.json] "
        "https://api.vworld.kr/req/wmts/vector/S7/tile "
        "https://api.vworld.kr/req/tms/1.0.0/S8/Base/11/1/2.png"
    )
    redacted = redact_credentials_in_text(sample)
    for secret in ("S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"):
        assert secret not in redacted
    assert "apikey=***" in redacted
    assert "api-key=***" in redacted
    assert "auth-key=***" in redacted
    assert "service-key=***" in redacted
    assert "/req/wmts/vector/getTile/***/1/2/3.pbf)" in redacted
    assert "/req/wmts/vector/getStyle/***/style.json]" in redacted
    assert "/req/wmts/vector/***/tile" in redacted
    assert "/req/tms/1.0.0/***/Base/11/1/2.png" in redacted
