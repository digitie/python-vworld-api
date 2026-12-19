"""원천 응답 형식 변경(schema drift) 감지.

이 라이브러리는 REST JSON 응답을 dict로 그대로 돌려주므로 값 변환은 하지 않는다. 대신 소비자가
읽는 항목 키(Search ``items``의 ``title``·``point.x`` …, Geocoder ``result.point`` …)를
문서·실측으로 고정해 두고, 원천이 이름을 바꾸면 조용히 빈 값으로 흐르지 않게 막는다.

- 값이 빈 것(``""``·null)은 정상이다 — 원천이 키를 보냈다.
- 응답 항목이 1개 이상인데 어떤 기대 키가 **모든 항목에서** 없으면 형식 변경이다. 일부
  항목에서만 없는 것은 희소 필드라 정상이다.
- 알려진 키 밖의 새 키는 그것만으로 실패시키지 않는다(원천이 키를 더하는 건 흔하다). 형식
  변경을 낼 때 메시지에 같이 싣는다(사라진 이름과 닮은 키 먼저) — 바뀐 이름을 찾는 단서다.

키는 한 단계 중첩까지 점 경로(``point.x``)로 본다. 표는 2026-12-02 실제 응답에서 확인했다
(``tests/data/live_2026-12-02``).
"""

from __future__ import annotations

import difflib
import logging
import warnings
from collections.abc import Iterable, Mapping
from typing import Any, Literal

from .exceptions import (
    VworldInvalidParameterError,
    VworldSchemaDriftError,
    VworldServerError,
)

SchemaDriftMode = Literal["raise", "warn"]
"""``raise``(기본) — :class:`VworldSchemaDriftError`. ``warn`` — 경고만 낸다."""

FieldPaths = Mapping[str, tuple[str, ...]]
"""필드 이름 → 원천 키 경로 alias 목록."""

MAX_UNKNOWN_KEYS = 10

#: 형식 변경은 ``warnings``(기본 필터는 같은 위치 경고를 한 번만 보여 준다)와 별도로
#: 이 logger에 매번 WARNING으로 남긴다(값 없는 같은 메시지). 장기 수집기는 이 logger를 본다.
logger = logging.getLogger("vworld")


class VworldSchemaDriftWarning(UserWarning):
    """``schema_drift="warn"``일 때 형식 변경을 알리는 경고."""


def _paths(*names: str) -> FieldPaths:
    return {name: (name,) for name in names}


_POINT = ("point.x", "point.y")
SEARCH_ITEM_FIELDS: Mapping[str, FieldPaths] = {
    "place": _paths("id", "title", "category", "address.road", "address.parcel", *_POINT),
    # ``address.bldnmdc``(건물명 상세)는 도로명 검색에만 있다 — 지번 검색 응답에는 키가 없다.
    "address": _paths(
        "id",
        "address.zipcode",
        "address.category",
        "address.road",
        "address.parcel",
        "address.bldnm",
        *_POINT,
    ),
    "district": _paths("id", "title", "geometry", *_POINT),
    "road": _paths("id", "title", "district", "geometry"),
}
GETCOORD_RESULT_FIELDS: FieldPaths = _paths("crs", *_POINT)
_STRUCTURE = tuple(
    f"structure.{level}"
    for level in (
        "level0",
        "level1",
        "level2",
        "level3",
        "level4L",
        "level4LC",
        "level4A",
        "level4AC",
        "level5",
        "detail",
    )
)
# ``zipcode``는 ``zipcode=true``일 때만, ``structure``는 ``simple=false``일 때만 온다.
GETADDRESS_RESULT_FIELDS: FieldPaths = _paths("type", "text", "zipcode", *_STRUCTURE)
GETADDRESS_STRUCTURE = frozenset(_STRUCTURE)
# GetFeature의 ``properties`` 키는 데이터셋(레이어)마다 달라 여기서 고정하지 않는다.
# ``geometry``는 ``geometry=true``, ``properties``는 ``attribute=true``일 때만 온다.
DATA_FEATURE_FIELDS: FieldPaths = _paths("type", "id", "geometry", "properties")


def validate_mode(mode: str) -> SchemaDriftMode:
    if mode not in ("raise", "warn"):
        raise VworldInvalidParameterError("schema_drift must be 'raise' or 'warn'")
    return "raise" if mode == "raise" else "warn"


def check_schema_drift(
    rows: Iterable[Mapping[str, Any]],
    *,
    endpoint: str,
    fields: FieldPaths,
    optional: Iterable[str] = (),
    mode: SchemaDriftMode = "raise",
) -> None:
    """응답 항목 전체에서 기대 키가 통째로 사라졌는지 본다."""

    present: set[str] = set()
    seen = False
    for row in rows:
        seen = True
        for key, value in row.items():
            present.add(str(key))
            if isinstance(value, Mapping):
                present.update(f"{key}.{sub}" for sub in value)
    if not seen:
        return
    skip = set(optional)
    missing = {
        name: aliases
        for name, aliases in fields.items()
        if name not in skip and not any(alias in present for alias in aliases)
    }
    if not missing:
        return
    known = {alias for aliases in fields.values() for alias in aliases}
    # 부모 키(``point``)는 자식 경로로 이미 표현된다.
    known.update(alias.split(".", 1)[0] for alias in list(known))
    unknown = _rank_unknown(
        sorted(present - known), [alias for aliases in missing.values() for alias in aliases]
    )
    error = VworldSchemaDriftError(endpoint, missing, unknown)
    logger.warning(str(error))
    if mode == "raise":
        raise error
    warnings.warn(str(error), VworldSchemaDriftWarning, stacklevel=3)


def ok_result(
    payload: Mapping[str, Any], endpoint: str, container: type[Mapping[str, Any]] | type[list[Any]]
) -> Any:
    """``status`` OK 응답의 ``response.result``.

    없거나 기대한 컨테이너(Search·Geocoder ``getcoord``·GetFeature는 object, ``getaddress``는
    list)가 아니면 형식 변경이다 — 검사를 건너뛰고 정상 응답으로 돌려주지 않는다.
    """

    root = payload.get("response")
    result = root.get("result") if isinstance(root, Mapping) else None
    if result is None:
        raise VworldServerError(f"{endpoint}: OK response has no response.result")
    if not isinstance(result, container):
        expected = "object" if container is Mapping else "list"
        raise VworldServerError(
            f"{endpoint}: response.result must be {expected}, got {type(result).__name__}"
        )
    if isinstance(result, list) and not all(isinstance(row, Mapping) for row in result):
        raise VworldServerError(f"{endpoint}: response.result items must be objects")
    return result


def _rank_unknown(unknown: list[str], missing_aliases: list[str]) -> tuple[str, ...]:
    similar: list[str] = []
    for alias in missing_aliases:
        for match in difflib.get_close_matches(alias, unknown, n=3, cutoff=0.6):
            if match not in similar:
                similar.append(match)
    rest = [key for key in unknown if key not in similar]
    return tuple((similar + rest)[:MAX_UNKNOWN_KEYS])
