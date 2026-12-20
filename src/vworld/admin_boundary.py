"""VWorld 행정구역 경계(Track B: ``sido``/``sigg``/``emd``/``ri``) 정규화 및 조회 헬퍼.

``maplibre-vworld-react``의 ``<AdminBoundaryLayer data={...} />``와 바로 호환되는
표준 GeoJSON ``FeatureCollection``과 ``__vworld_*`` 속성을 생성합니다.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from ._http import _raise_for_vworld_status
from ._params import bbox as bbox_param
from ._params import validate_page, validate_page_size
from .exceptions import VworldAuthError, VworldInvalidParameterError, VworldServerError
from .models import BBoxLike, Crs

AdminBoundaryLevel = Literal["sido", "sigg", "emd", "ri"]
AdminBoundarySource = Literal["ogc", "data-api"]

ADMIN_CODE_PROP = "__vworld_code"
ADMIN_NAME_PROP = "__vworld_name"
ADMIN_FULL_NAME_PROP = "__vworld_full_name"
ADMIN_LEVEL_PROP = "__vworld_level"

_ADMIN_CODE_RE = re.compile(r"^[A-Za-z0-9_-]+$")


class AdminBoundaryDatasetMeta(BaseModel):
    """행정구역 경계 레벨별 VWorld OGC / 2D Data 데이터셋 메타데이터."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    level: AdminBoundaryLevel
    ogc_collection: str
    data_api_id: str
    code_field: str
    name_field: str
    full_name_field: str | None = None
    default_min_zoom: int
    default_max_zoom: int


ADMIN_BOUNDARY_DATASETS: dict[AdminBoundaryLevel, AdminBoundaryDatasetMeta] = {
    "sido": AdminBoundaryDatasetMeta(
        level="sido",
        ogc_collection="lt_c_adsido",
        data_api_id="LT_C_ADSIDO_INFO",
        code_field="ctprvn_cd",
        name_field="ctp_kor_nm",
        full_name_field=None,
        default_min_zoom=6,
        default_max_zoom=9,
    ),
    "sigg": AdminBoundaryDatasetMeta(
        level="sigg",
        ogc_collection="lt_c_adsigg",
        data_api_id="LT_C_ADSIGG_INFO",
        code_field="sig_cd",
        name_field="sig_kor_nm",
        full_name_field="full_nm",
        default_min_zoom=10,
        default_max_zoom=12,
    ),
    "emd": AdminBoundaryDatasetMeta(
        level="emd",
        ogc_collection="lt_c_ademd",
        data_api_id="LT_C_ADEMD_INFO",
        code_field="emd_cd",
        name_field="emd_kor_nm",
        full_name_field="full_nm",
        default_min_zoom=13,
        default_max_zoom=15,
    ),
    "ri": AdminBoundaryDatasetMeta(
        level="ri",
        ogc_collection="lt_c_adri",
        data_api_id="LT_C_ADRI_INFO",
        code_field="li_cd",
        name_field="li_kor_nm",
        full_name_field="full_nm",
        default_min_zoom=16,
        default_max_zoom=19,
    ),
}


def get_admin_boundary_dataset(level: str) -> AdminBoundaryDatasetMeta:
    """행정구역 레벨에 해당하는 데이터셋 메타데이터를 반환합니다."""

    normalized = level.strip().lower()
    if normalized == "sido":
        return ADMIN_BOUNDARY_DATASETS["sido"]
    if normalized == "sigg":
        return ADMIN_BOUNDARY_DATASETS["sigg"]
    if normalized == "emd":
        return ADMIN_BOUNDARY_DATASETS["emd"]
    if normalized == "ri":
        return ADMIN_BOUNDARY_DATASETS["ri"]
    raise VworldInvalidParameterError("level must be one of 'sido', 'sigg', 'emd', or 'ri'")


def resolve_admin_level_for_zoom(zoom: float) -> AdminBoundaryLevel:
    """지도 줌 레벨에 맞는 행정구역 경계 레벨을 선택합니다.

    - ``zoom < 10`` (또는 비유한 값): 광역시도 (``sido``)
    - ``10 <= zoom < 13``: 시군구 (``sigg``)
    - ``13 <= zoom < 16``: 읍면동 (``emd``)
    - ``zoom >= 16``: 리 (``ri``)
    """

    if isinstance(zoom, bool) or not math.isfinite(zoom) or zoom < 10:
        return "sido"
    if zoom < 13:
        return "sigg"
    if zoom < 16:
        return "emd"
    return "ri"


def sanitize_admin_codes(codes: Sequence[str] | None) -> list[str]:
    """CQL2/``attrFilter`` 인젝션을 막기 위해 허용 문자(``A-Za-z0-9_-``) 코드만 남깁니다."""

    if codes is None or isinstance(codes, str | bytes):
        return []
    result: list[str] = []
    for raw in codes:
        if not isinstance(raw, str):
            continue
        text = raw.strip()
        if _ADMIN_CODE_RE.match(text):
            result.append(text)
    return result


def _selection_codes(codes: Sequence[str] | None) -> list[str]:
    # 잘못된 선택 조건을 필터 없는 전체 조회로 바꾸지 않는다.
    valid = sanitize_admin_codes(codes)
    if isinstance(codes, str | bytes) or (codes and not valid):
        raise VworldInvalidParameterError("codes must contain a valid administrative code")
    return valid


def _make_admin_boundary_ogc_params(
    meta: AdminBoundaryDatasetMeta,
    *,
    bbox: BBoxLike | None = None,
    codes: Sequence[str] | None = None,
    limit: int = 200,
    crs: str | Crs = Crs.WGS84,
    page: int = 1,
) -> tuple[str, dict[str, Any]]:
    validate_page_size(limit)
    validate_page(page)
    params: dict[str, Any] = {
        "f": "application/geo+json",
        "limit": limit,
        "crs": crs,
        "bbox": bbox_param(bbox),
    }
    clean_codes = _selection_codes(codes)
    if len(clean_codes) == 1:
        params["filter"] = f"{meta.code_field}='{clean_codes[0]}'"
        params["filter-lang"] = "cql2-text"
    elif len(clean_codes) > 1:
        quoted = ",".join(f"'{code}'" for code in clean_codes)
        params["filter"] = f"{meta.code_field} IN ({quoted})"
        params["filter-lang"] = "cql2-text"
    if page > 1:
        params["startIndex"] = (page - 1) * limit
    path = f"/ogc/features/collections/{meta.ogc_collection}/items"
    return path, params


def _make_admin_boundary_data_params(
    meta: AdminBoundaryDatasetMeta,
    *,
    bbox: BBoxLike | None = None,
    codes: Sequence[str] | None = None,
    limit: int = 200,
    crs: str | Crs = Crs.WGS84,
    page: int = 1,
) -> dict[str, Any]:
    validate_page_size(limit)
    validate_page(page)
    bbox_str = bbox_param(bbox)
    geom_filter = f"BOX({bbox_str})" if bbox_str is not None else None
    clean_codes = _selection_codes(codes)
    attr_filter: str | None = None
    if len(clean_codes) == 1:
        attr_filter = f"{meta.code_field}:=:{clean_codes[0]}"
    elif len(clean_codes) > 1:
        attr_filter = f"{meta.code_field}:in:{','.join(clean_codes)}"
    return {
        "service": "data",
        "request": "GetFeature",
        "version": "2.0",
        "format": "json",
        "errorformat": "json",
        "data": meta.data_api_id,
        "geometry": True,
        "attribute": True,
        "crs": crs,
        "size": limit,
        "page": page,
        "geomFilter": geom_filter,
        "attrFilter": attr_filter,
    }


def _is_polygon_geometry(geom: Any) -> bool:
    if not isinstance(geom, Mapping):
        return False
    geom_type = geom.get("type")
    coordinates = geom.get("coordinates")
    return geom_type in ("Polygon", "MultiPolygon") and isinstance(coordinates, list)


def _read_string_prop(props: Mapping[str, Any], key: str | None) -> str | None:
    if not key:
        return None
    val = props.get(key)
    if isinstance(val, str):
        stripped = val.strip()
        return stripped if stripped else None
    if isinstance(val, int | float) and not isinstance(val, bool) and math.isfinite(val):
        return str(val)
    return None


def normalize_admin_feature_collection(
    raw: Any,
    level: AdminBoundaryLevel,
) -> dict[str, Any]:
    """OGC API Features GeoJSON 또는 2D Data API 2.0 JSON을 정규화합니다.

    - 2D Data API ``response.status == 'NOT_FOUND'``는 빈 ``FeatureCollection``을 반환합니다.
    - 2D Data API ``ERROR`` 또는 OGC Problem JSON 오류는 도메인 예외를 발생시킵니다.
    - ``Polygon``/``MultiPolygon`` 피처만 남기고 ``__vworld_code``, ``__vworld_name``,
      ``__vworld_full_name``, ``__vworld_level`` 속성을 주입합니다.
    """

    meta = get_admin_boundary_dataset(level)
    if not isinstance(raw, Mapping):
        raise VworldServerError("VWorld admin boundary response is not a JSON object")

    raw_features: list[Any]
    response_obj = raw.get("response")
    if isinstance(response_obj, Mapping):
        status = str(response_obj.get("status", "")).upper()
        if status == "NOT_FOUND":
            return {"type": "FeatureCollection", "features": []}
        if status != "OK":
            _raise_for_vworld_status(dict(raw))
            raise VworldServerError(f"unexpected VWorld Data API status: {status or '<missing>'}")
        result = response_obj.get("result")
        fc = result.get("featureCollection") if isinstance(result, Mapping) else None
        fc_features = fc.get("features") if isinstance(fc, Mapping) else None
        raw_features = list(fc_features) if isinstance(fc_features, list) else []
    elif raw.get("type") == "FeatureCollection" and isinstance(raw.get("features"), list):
        raw_features = list(raw["features"])
    elif isinstance(raw.get("code"), str) and isinstance(raw.get("status"), int):
        code = raw["code"]
        status_code = raw["status"]
        detail = str(raw.get("detail") or raw.get("title") or "OGC API error")
        message = f"VWorld OGC API error ({code}): {detail}"
        if status_code in (401, 403):
            raise VworldAuthError(message)
        raise VworldServerError(message)
    else:
        raise VworldServerError("Unrecognized VWorld admin boundary response shape")

    features: list[dict[str, Any]] = []
    for candidate in raw_features:
        if not isinstance(candidate, Mapping):
            continue
        geom = candidate.get("geometry")
        if not isinstance(geom, Mapping) or not _is_polygon_geometry(geom):
            continue
        raw_props = candidate.get("properties")
        props: dict[str, Any] = dict(raw_props) if isinstance(raw_props, Mapping) else {}

        raw_id = candidate.get("id")
        id_fallback = (
            str(raw_id) if isinstance(raw_id, str | int) and not isinstance(raw_id, bool) else ""
        )
        code = (
            _read_string_prop(props, ADMIN_CODE_PROP)
            or _read_string_prop(props, meta.code_field)
            or id_fallback
        )
        name = (
            _read_string_prop(props, ADMIN_NAME_PROP)
            or _read_string_prop(props, meta.name_field)
            or _read_string_prop(props, meta.full_name_field)
            or code
        )
        full_name = (
            _read_string_prop(props, ADMIN_FULL_NAME_PROP)
            or _read_string_prop(props, meta.full_name_field)
            or name
        )

        feature: dict[str, Any] = {
            "type": "Feature",
            "geometry": dict(geom),
            "properties": {
                **props,
                ADMIN_CODE_PROP: code,
                ADMIN_NAME_PROP: name,
                ADMIN_FULL_NAME_PROP: full_name,
                ADMIN_LEVEL_PROP: meta.level,
            },
        }
        if code:
            feature["id"] = code
        features.append(feature)

    return {
        "type": "FeatureCollection",
        "features": features,
    }
