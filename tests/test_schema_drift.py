"""원천 응답 형식 변경(schema drift) 감지 — 키 부재와 값 비어 있음을 구분한다."""

from __future__ import annotations

import json
import logging
import pickle
import warnings
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from vworld import (
    VworldClient,
    VworldNoDataError,
    VworldSchemaDriftError,
    VworldSchemaDriftWarning,
    VworldServerError,
    response_items,
)

BASE = "https://api.vworld.kr"
_LIVE = Path(__file__).parent / "data" / "live_2026-12-02"


def _live(name: str) -> dict[str, Any]:
    value = json.loads((_LIVE / f"{name}.json").read_text(encoding="utf-8"))
    assert isinstance(value, dict)
    return value


@pytest.mark.parametrize(
    ("name", "call"),
    [
        ("search_place", lambda c: c.search_place("판교역")),
        ("search_address_road", lambda c: c.search_address("판교역로 166")),
        ("search_address_parcel", lambda c: c.search_address("삼평동 681", category="parcel")),
        ("search_district", lambda c: c.search_district("삼평동")),
        ("search_road", lambda c: c.search_road("판교역로")),
        ("getcoord_road", lambda c: c.get_coord("판교역로 166", "road")),
        ("getcoord_parcel", lambda c: c.get_coord("백현동 532", "parcel")),
        ("getaddress_both", lambda c: c.get_address((127.1112, 37.3948))),
        ("data_feature", lambda c: c.get_data_feature("LT_C_ADEMD_INFO", geometry=False)),
    ],
)
async def test_live_responses_pass_the_guard(client, http_mock, name, call) -> None:
    """2026-12-02 실제 응답 9종이 현재 기대 키 표와 맞는다."""

    path = "/req/data" if name == "data_feature" else "/req/search"
    if name.startswith(("getcoord", "getaddress")):
        path = "/req/address"
    http_mock.add("GET", BASE + path, json=_live(name))

    payload = await call(client)

    assert payload["response"]["status"] == "OK"


def test_data_feature_items_come_from_the_feature_collection() -> None:
    """GetFeature는 ``result.items``가 아니라 ``featureCollection.features``다."""

    payload = _live("data_feature")

    items = response_items(payload)

    assert "items" not in payload["response"]["result"]
    assert items and items[0]["properties"]["emd_kor_nm"]


async def test_iter_data_feature_items_yields_live_features(client, http_mock) -> None:
    http_mock.add("GET", BASE + "/req/data", json=_live("data_feature"))

    items = [
        item
        async for item in client.iter_data_feature_items("LT_C_ADEMD_INFO", geometry=False)
    ]

    expected = _live("data_feature")["response"]["result"]["featureCollection"]["features"]
    assert [item["properties"]["emd_cd"] for item in items] == [
        feature["properties"]["emd_cd"] for feature in expected
    ]
    assert items


async def test_renamed_search_key_raises_without_values(client, http_mock) -> None:
    payload = _live("search_place")
    for item in payload["response"]["result"]["items"]:
        item["name"] = item.pop("title")
    http_mock.add("GET", BASE + "/req/search", json=payload)

    with pytest.raises(VworldSchemaDriftError) as caught:
        await client.search_place("판교역")

    error = caught.value
    assert isinstance(error, VworldServerError)
    assert error.missing == {"title": ("title",)}
    assert error.unknown_keys == ("name",)
    assert "판교" not in str(error)


async def test_nested_point_rename_is_detected(client, http_mock) -> None:
    payload = _live("getcoord_road")
    point = payload["response"]["result"].pop("point")
    payload["response"]["result"]["coord"] = point
    http_mock.add("GET", BASE + "/req/address", json=payload)

    with pytest.raises(VworldSchemaDriftError) as caught:
        await client.get_coord("판교역로 166", "road")

    assert set(caught.value.missing) == {"point.x", "point.y"}
    assert {"coord.x", "coord.y"} <= set(caught.value.unknown_keys[:3])


async def test_key_missing_on_some_items_is_sparse(client, http_mock) -> None:
    payload = _live("search_place")
    del payload["response"]["result"]["items"][0]["category"]
    http_mock.add("GET", BASE + "/req/search", json=payload)

    result = await client.search_place("판교역")

    assert result["response"]["result"]["items"][1]["category"]


async def test_empty_value_is_normal(client, http_mock) -> None:
    payload = _live("search_address_road")
    for item in payload["response"]["result"]["items"]:
        item["address"]["bldnm"] = ""
    http_mock.add("GET", BASE + "/req/search", json=payload)

    await client.search_address("판교역로 166")


async def test_reverse_geocode_without_zipcode_or_structure_is_not_drift(
    client, http_mock
) -> None:
    payload = _live("getaddress_both")
    for row in payload["response"]["result"]:
        row.pop("zipcode")
        row.pop("structure")
    http_mock.add("GET", BASE + "/req/address", json=payload)

    await client.get_address((127.1112, 37.3948), zipcode=False, simple=True)

    http_mock.add("GET", BASE + "/req/address", json=payload)
    with pytest.raises(VworldSchemaDriftError, match="zipcode"):
        await client.get_address((127.1112, 37.3948))


async def test_ok_without_result_is_not_an_empty_answer(client, http_mock) -> None:
    payload = _live("search_place")
    del payload["response"]["result"]
    http_mock.add("GET", BASE + "/req/search", json=payload)

    with pytest.raises(VworldServerError, match=r"no response\.result"):
        await client.search_place("판교역")


@pytest.mark.parametrize("status", [None, "SUCCESS"])
async def test_unknown_or_missing_status_is_rejected(client, http_mock, status) -> None:
    payload = _live("search_place")
    if status is None:
        del payload["response"]["status"]
    else:
        payload["response"]["status"] = status
    http_mock.add("GET", BASE + "/req/search", json=payload)

    with pytest.raises(VworldServerError, match=r"unexpected response\.status"):
        await client.search_place("판교역")


async def test_not_found_still_raises_no_data(client, http_mock) -> None:
    http_mock.add("GET", BASE + "/req/search", json=_live("search_notfound"))

    with pytest.raises(VworldNoDataError):
        await client.search_place("없는곳")


async def test_warn_mode_returns_payload_and_warns(http_mock) -> None:
    payload = _live("search_place")
    for item in payload["response"]["result"]["items"]:
        item.pop("point")
    http_mock.add("GET", BASE + "/req/search", json=payload)

    async with VworldClient(
        "test-key", retry_backoff=0, max_rps=1000, schema_drift="warn"
    ) as warn_client:
        with pytest.warns(VworldSchemaDriftWarning, match="point.x"):
            result = await warn_client.search_place("판교역")

    assert result["response"]["result"]["items"]


def test_invalid_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="schema_drift"):
        VworldClient("test-key", schema_drift="ignore")  # type: ignore[arg-type]


def test_drift_error_survives_pickle() -> None:
    error = VworldSchemaDriftError("/req/search", {"title": ("title",)}, ("name",))

    restored = pickle.loads(pickle.dumps(error))

    assert restored.missing == error.missing
    assert restored.unknown_keys == ("name",)
    assert str(restored) == str(error)


def test_live_fixtures_do_not_carry_the_key() -> None:
    for path in _LIVE.glob("*.json"):
        text = path.read_text(encoding="utf-8")
        assert "key=" not in text
        assert deepcopy(json.loads(text))


@pytest.mark.parametrize(
    ("name", "path", "call", "wrong"),
    [
        ("getcoord_road", "/req/address", lambda c: c.get_coord("판교역로 166", "road"), []),
        ("getaddress_both", "/req/address", lambda c: c.get_address((127.1, 37.4)), {}),
        ("search_place", "/req/search", lambda c: c.search_place("판교역"), []),
        ("data_feature", "/req/data", lambda c: c.get_data_feature("LT_C_ADEMD_INFO"), []),
    ],
)
async def test_wrong_result_container_raises_instead_of_skipping(
    client, http_mock, name, path, call, wrong
) -> None:
    """``result``의 list/object 형태가 바뀌면 검사를 건너뛰지 않고 오류다."""

    payload = _live(name)
    payload["response"]["result"] = wrong
    http_mock.add("GET", BASE + path, json=payload)

    with pytest.raises(VworldServerError, match=r"response\.result must be"):
        await call(client)


async def test_reverse_geocode_rows_must_be_objects(client, http_mock) -> None:
    payload = _live("getaddress_both")
    payload["response"]["result"] = ["not-an-object"]
    http_mock.add("GET", BASE + "/req/address", json=payload)

    with pytest.raises(VworldServerError, match="items must be objects"):
        await client.get_address((127.1, 37.4))


async def test_every_drift_is_logged_not_only_warned_once(http_mock, caplog) -> None:
    payload = _live("search_place")
    for item in payload["response"]["result"]["items"]:
        item.pop("point")

    async with VworldClient(
        "test-key", retry_backoff=0, max_rps=1000, schema_drift="warn"
    ) as warn_client:
        with caplog.at_level(logging.WARNING, logger="vworld"), warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for _ in range(2):
                http_mock.add("GET", BASE + "/req/search", json=deepcopy(payload))
                await warn_client.search_place("판교역")

    records = [r for r in caplog.records if r.name == "vworld" and "point.x" in r.message]
    assert len(records) == 2
    assert "판교" not in records[0].message
