"""High-level client for VWorld HTTP endpoints."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Mapping, Sequence
from enum import Enum
from pathlib import Path
from typing import Any, Literal, TypeAlias
from urllib.parse import quote, urlencode

from ._http import _VworldHttp
from ._params import (
    bbox as bbox_param,
)
from ._params import (
    clean_params,
    csv,
    pixel_size,
    point,
    validate_page,
    validate_page_size,
    validate_static_size,
    validate_zoom,
)
from ._ratelimit import AsyncTokenBucket
from ._schema_drift import (
    DATA_FEATURE_FIELDS,
    GETADDRESS_RESULT_FIELDS,
    GETADDRESS_STRUCTURE,
    GETCOORD_RESULT_FIELDS,
    SEARCH_ITEM_FIELDS,
    SchemaDriftMode,
    check_schema_drift,
    ok_result,
    validate_mode,
)
from .admin_boundary import (
    AdminBoundaryLevel,
    AdminBoundarySource,
    _make_admin_boundary_data_params,
    _make_admin_boundary_ogc_params,
    get_admin_boundary_dataset,
    normalize_admin_feature_collection,
)
from .exceptions import VworldAuthError, VworldInvalidParameterError, VworldNoDataError
from .models import (
    AddressCategory,
    AddressType,
    BBoxLike,
    BinaryResponse,
    Crs,
    DistrictCategory,
    ImageFormat,
    LegendType,
    PointLike,
    ReverseGeocodeType,
    SearchType,
    StaticMapBase,
    TextResponse,
    TileLayer,
    _require_lat,
    _require_lon,
)
from .pagination import iter_pages as iter_vworld_pages
from .pagination import response_items

JsonObject = dict[str, Any]
SearchCategory: TypeAlias = (
    str
    | AddressCategory
    | DistrictCategory
    | list[str | AddressCategory | DistrictCategory]
    | tuple[str | AddressCategory | DistrictCategory, ...]
)
StringList: TypeAlias = str | list[str] | tuple[str, ...]


_REST_VERSION = "2.0"
_DEFAULT_FORMAT = "json"
_DEFAULT_ERROR_FORMAT = "json"
_DEFAULT_CRS = Crs.WGS84
_DEFAULT_OGC_CRS = Crs.GOOGLE_MERCATOR

_TILE_ZOOM_RANGES: dict[str, tuple[int, int]] = {
    TileLayer.BASE.value: (6, 19),
    TileLayer.WHITE.value: (6, 18),
    TileLayer.MIDNIGHT.value: (6, 18),
    TileLayer.HYBRID.value: (6, 19),
    TileLayer.SATELLITE.value: (6, 19),
}

_TILE_EXTENSIONS: dict[str, str] = {
    TileLayer.BASE.value: "png",
    TileLayer.WHITE.value: "png",
    TileLayer.MIDNIGHT.value: "png",
    TileLayer.HYBRID.value: "png",
    TileLayer.SATELLITE.value: "jpeg",
}

OverseasSatelliteCategory = Literal["cities", "disaster"]
OverseasSatelliteEndpoint = Literal["wmts", "ogc-tiles"]
OverseasSatelliteFormat = Literal["png", "jpeg"]

VWORLD_OVERSEAS_SATELLITE_MAX_ZOOM: dict[OverseasSatelliteCategory, int] = {
    "cities": 18,
    "disaster": 16,
}


def _validate_path_segment(value: str | int, field_name: str) -> str:
    trimmed = str(value).strip()
    if not trimmed or trimmed in {".", ".."} or "/" in trimmed or "\\" in trimmed:
        raise VworldInvalidParameterError(f"invalid path segment for {field_name}: {value!r}")
    return trimmed


def _normalize_overseas_satellite_args(
    category: str,
    year: int | str,
    city: str,
    tile_format: str,
    endpoint: str,
) -> tuple[OverseasSatelliteCategory, str, str, OverseasSatelliteFormat, OverseasSatelliteEndpoint]:
    normalized_category = category.strip().lower()
    if normalized_category not in ("cities", "disaster"):
        raise VworldInvalidParameterError("category must be 'cities' or 'disaster'")
    safe_category: OverseasSatelliteCategory = (
        "disaster" if normalized_category == "disaster" else "cities"
    )
    safe_year = _validate_path_segment(year, "year")
    safe_city = _validate_path_segment(city, "city")
    normalized_format = tile_format.strip().lower()
    if normalized_format not in ("png", "jpeg"):
        raise VworldInvalidParameterError("format must be 'png' or 'jpeg'")
    safe_format: OverseasSatelliteFormat = "jpeg" if normalized_format == "jpeg" else "png"
    normalized_endpoint = endpoint.strip().lower()
    if normalized_endpoint not in ("wmts", "ogc-tiles"):
        raise VworldInvalidParameterError("endpoint must be 'wmts' or 'ogc-tiles'")
    safe_endpoint: OverseasSatelliteEndpoint = (
        "ogc-tiles" if normalized_endpoint == "ogc-tiles" else "wmts"
    )
    return safe_category, safe_year, safe_city, safe_format, safe_endpoint


def overseas_satellite_tile_url_template(
    api_key: str,
    *,
    category: OverseasSatelliteCategory,
    year: int | str,
    city: str,
    format: OverseasSatelliteFormat = "png",
    endpoint: OverseasSatelliteEndpoint = "wmts",
    domain: str | None = None,
) -> str:
    """해외 위성영상 테마 36종(``cities``/``disaster``) 타일 URL 템플릿을 생성합니다.

    - ``wmts`` (기본): ``.../{z}/{x}/{y}.{ext}`` (열/행 ``x/y`` 순서)
    - ``ogc-tiles``: ``.../WebMercatorQuad/{z}/{y}/{x}?f=image%2F{ext}&key={key}``
      (행/열 ``y/x`` 순서)
    """

    key_clean = _normalize_api_key(api_key)
    if not key_clean:
        raise VworldInvalidParameterError("api_key must not be empty")
    safe_category, safe_year, safe_city, safe_format, safe_endpoint = (
        _normalize_overseas_satellite_args(category, year, city, format, endpoint)
    )
    encoded_year = quote(safe_year, safe="")
    encoded_city = quote(safe_city, safe="")
    if safe_endpoint == "ogc-tiles":
        collection_id = f"{safe_category}_{encoded_year}_{encoded_city}"
        query: list[tuple[str, str]] = [("f", f"image/{safe_format}"), ("key", key_clean)]
        if domain is not None and domain.strip():
            query.append(("domain", domain.strip()))
        return (
            f"{_VworldHttp.BASE_URL}/ogc/tiles/collections/{collection_id}"
            f"/tiles/WebMercatorQuad/{{z}}/{{y}}/{{x}}?{urlencode(query)}"
        )
    encoded_key = quote(key_clean, safe="")
    return (
        f"{_VworldHttp.BASE_URL}/req/wmts/1.0.0/{encoded_key}/Satellite/themes/"
        f"{safe_category}/{encoded_year}/{encoded_city}/{{z}}/{{x}}/{{y}}.{safe_format}"
    )


def _attr_filter(value: str | list[str] | tuple[str, ...] | None) -> str | None:
    if value is None or isinstance(value, str):
        return value
    return "|".join(value)


def _text_value(value: str | Enum) -> str:
    return str(value.value) if isinstance(value, Enum) else str(value)


def _with_domain_params(
    params: JsonObject, instance_domain: str | None, domain: str | None = None
) -> JsonObject:
    if domain is not None:
        params["domain"] = domain
    elif instance_domain:
        params["domain"] = instance_domain
    return params


def _make_search_params(
    query: str,
    type: str | SearchType,
    *,
    category: SearchCategory | None,
    size: int,
    page: int,
    bbox: BBoxLike | None,
    crs: str | Crs,
    callback: str | None,
) -> JsonObject:
    if not query or not query.strip():
        raise VworldInvalidParameterError("query must not be empty")
    normalized_type = _text_value(type).lower()
    if normalized_type not in {"place", "address", "district", "road"}:
        raise VworldInvalidParameterError("type must be place, address, district, or road")
    if normalized_type in {"address", "district"} and category is None:
        raise VworldInvalidParameterError("category is required for address and district search")
    validate_page_size(size)
    validate_page(page)
    return {
        "service": "search",
        "request": "search",
        "version": _REST_VERSION,
        "format": _DEFAULT_FORMAT,
        "errorformat": _DEFAULT_ERROR_FORMAT,
        "query": query,
        "type": normalized_type,
        "category": csv(category),
        "size": size,
        "page": page,
        "bbox": bbox_param(bbox),
        "crs": crs,
        "callback": callback,
    }


def _make_get_coord_params(
    address: str,
    type: str | AddressType,
    *,
    refine: bool,
    simple: bool,
    crs: str | Crs,
    callback: str | None,
) -> JsonObject:
    if not address or not address.strip():
        raise VworldInvalidParameterError("address must not be empty")
    normalized_type = _text_value(type).lower()
    if normalized_type not in {"road", "parcel"}:
        raise VworldInvalidParameterError("type must be road or parcel")
    return {
        "service": "address",
        "request": "getcoord",
        "version": _REST_VERSION,
        "format": _DEFAULT_FORMAT,
        "errorformat": _DEFAULT_ERROR_FORMAT,
        "type": normalized_type,
        "address": address,
        "refine": refine,
        "simple": simple,
        "crs": crs,
        "callback": callback,
    }


def _make_get_address_params(
    point_value: PointLike,
    *,
    type: str | ReverseGeocodeType,
    zipcode: bool,
    simple: bool,
    crs: str | Crs,
    callback: str | None,
) -> JsonObject:
    normalized_type = _text_value(type).lower()
    if normalized_type not in {"road", "parcel", "both"}:
        raise VworldInvalidParameterError("type must be road, parcel, or both")
    return {
        "service": "address",
        "request": "getaddress",
        "version": _REST_VERSION,
        "format": _DEFAULT_FORMAT,
        "errorformat": _DEFAULT_ERROR_FORMAT,
        "point": point(point_value),
        "type": normalized_type,
        "zipcode": zipcode,
        "simple": simple,
        "crs": crs,
        "callback": callback,
    }


def _make_data_feature_params(
    data: str,
    *,
    geom_filter: str | None,
    attr_filter: StringList | None,
    columns: StringList | None,
    geometry: bool,
    attribute: bool,
    buffer: int | float | None,
    size: int,
    page: int,
    crs: str | Crs,
    callback: str | None,
) -> JsonObject:
    if not data or not data.strip():
        raise VworldInvalidParameterError("data must not be empty")
    validate_page_size(size)
    validate_page(page)
    return {
        "service": "data",
        "request": "GetFeature",
        "version": _REST_VERSION,
        "format": _DEFAULT_FORMAT,
        "errorformat": _DEFAULT_ERROR_FORMAT,
        "data": data,
        "geomFilter": geom_filter,
        "attrFilter": _attr_filter(attr_filter),
        "columns": csv(columns),
        "geometry": geometry,
        "attribute": attribute,
        "buffer": buffer,
        "size": size,
        "page": page,
        "crs": crs,
        "callback": callback,
    }


def _make_data_feature_type_params(
    data: str,
    *,
    crs: str | Crs,
    callback: str | None,
) -> JsonObject:
    if not data or not data.strip():
        raise VworldInvalidParameterError("data must not be empty")
    return {
        "service": "data",
        "request": "GetFeatureType",
        "version": _REST_VERSION,
        "format": _DEFAULT_FORMAT,
        "errorformat": _DEFAULT_ERROR_FORMAT,
        "data": data,
        "crs": crs,
        "callback": callback,
    }


def _make_legend_params(
    request: str,
    layer: str,
    *,
    style: str | None = None,
    type: str | LegendType = LegendType.ALL,
    format: str | ImageFormat = ImageFormat.PNG,
) -> JsonObject:
    if not layer or not layer.strip():
        raise VworldInvalidParameterError("layer must not be empty")
    type_value = _text_value(type).upper()
    if type_value not in {"ALL", "LAYER", "SUB"}:
        raise VworldInvalidParameterError("type must be ALL, LAYER, or SUB")
    return {
        "service": "image",
        "request": request,
        "version": _REST_VERSION,
        "format": format,
        "errorformat": _DEFAULT_ERROR_FORMAT,
        "layer": layer,
        "style": style,
        "type": type_value,
    }


def _make_static_map_params(
    *,
    center: PointLike,
    zoom: int,
    size: str | tuple[int, int],
    basemap: str | StaticMapBase = StaticMapBase.GRAPHIC,
    crs: str | Crs = _DEFAULT_CRS,
    format: str | ImageFormat = ImageFormat.PNG,
    layers: str | list[str] | tuple[str, ...] | None = None,
    styles: str | list[str] | tuple[str, ...] | None = None,
    marker: str | list[str] | tuple[str, ...] | None = None,
    route: str | list[str] | tuple[str, ...] | None = None,
) -> JsonObject:
    validate_zoom(zoom)
    validate_static_size(size)
    return {
        "service": "image",
        "request": "getmap",
        "version": _REST_VERSION,
        "format": format,
        "errorformat": _DEFAULT_ERROR_FORMAT,
        "basemap": basemap,
        "center": point(center),
        "crs": crs,
        "zoom": zoom,
        "size": pixel_size(size),
        "layers": csv(layers),
        "styles": csv(styles),
        "marker": marker,
        "route": route,
    }


def _make_wms_get_map_params(
    *,
    layers: str | list[str] | tuple[str, ...],
    bbox: BBoxLike,
    width: int,
    height: int,
    styles: str | list[str] | tuple[str, ...] | None = None,
    crs: str | Crs = _DEFAULT_OGC_CRS,
    format: str = "image/png",
    transparent: bool = False,
    bgcolor: str = "0xFFFFFF",
    exceptions: str = "text/xml",
    version: str = "1.3.0",
) -> JsonObject:
    if width <= 0 or height <= 0:
        raise VworldInvalidParameterError("width and height must be positive")
    layers_csv = csv(layers)
    if not layers_csv or not layers_csv.strip():
        raise VworldInvalidParameterError("layers must not be empty")
    return {
        "SERVICE": "WMS",
        "REQUEST": "GetMap",
        "VERSION": version,
        "LAYERS": layers_csv,
        "STYLES": csv(styles),
        "CRS": crs,
        "BBOX": bbox_param(bbox),
        "WIDTH": width,
        "HEIGHT": height,
        "FORMAT": format,
        "TRANSPARENT": transparent,
        "BGCOLOR": bgcolor,
        "EXCEPTIONS": exceptions,
    }


def _normalize_tile_layer(layer: str | TileLayer) -> str:
    text = layer.value if isinstance(layer, TileLayer) else str(layer)
    for valid in _TILE_ZOOM_RANGES:
        if text.lower() == valid.lower():
            return valid
    raise VworldInvalidParameterError("layer must be Base, white, midnight, Hybrid, or Satellite")


def _validate_tile(
    layer: str,
    tile_matrix: int,
    tile_row: int,
    tile_col: int,
    tile_type: str,
) -> None:
    min_zoom, max_zoom = _TILE_ZOOM_RANGES[layer]
    validate_zoom(tile_matrix, min_zoom=min_zoom, max_zoom=max_zoom)
    if tile_row < 0 or tile_col < 0:
        raise VworldInvalidParameterError("tile_row and tile_col must be non-negative")
    allowed = _TILE_EXTENSIONS[layer]
    if tile_type.lower() != allowed.lower():
        raise VworldInvalidParameterError(f"{layer} tile_type must be {allowed}")


def _validate_theme_tile(
    tile_matrix: int,
    tile_row: int,
    tile_col: int,
    tile_type: str,
) -> None:
    validate_zoom(tile_matrix, min_zoom=6, max_zoom=19)
    if tile_row < 0 or tile_col < 0:
        raise VworldInvalidParameterError("tile_row and tile_col must be non-negative")
    if tile_type.lower() not in {"png", "jpeg", "jpg"}:
        raise VworldInvalidParameterError("theme tile_type must be png, jpeg, or jpg")


def _read_env_file(path: str | os.PathLike[str]) -> dict[str, str]:
    env_path = Path(path)
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _normalize_api_key(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = "".join(str(value).split())
    return normalized or None


class VworldClient:
    """VWorld REST·OGC·이미지·타일 API의 native async 클라이언트."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        domain: str | None = None,
        timeout: float = 10.0,
        max_retries: int = 2,
        retry_backoff: float = 0.5,
        session: Any | None = None,
        max_rps: float = 5.0,
        rate_limiter: AsyncTokenBucket | None = None,
        schema_drift: SchemaDriftMode = "raise",
    ) -> None:
        """``schema_drift``: 응답 항목 전체에서 기대 키가 사라졌을 때(형식 변경)의 처리.

        기본 ``"raise"``는 :class:`vworld.VworldSchemaDriftError`, ``"warn"``은
        :class:`vworld.VworldSchemaDriftWarning`만 내고 응답을 그대로 돌려준다.
        """
        self.schema_drift = validate_mode(schema_drift)
        self.rate_limiter = rate_limiter if rate_limiter is not None else AsyncTokenBucket(max_rps)
        self.api_key = (
            _normalize_api_key(api_key)
            or _normalize_api_key(os.getenv("VWORLD_API_KEY"))
            or _normalize_api_key(os.getenv("VWORLD_KEY"))
        )
        self.domain = domain if domain is not None else os.getenv("VWORLD_DOMAIN")
        self.timeout = timeout
        self._http = (
            _VworldHttp(
                self.api_key,
                timeout=timeout,
                max_retries=max_retries,
                retry_backoff=retry_backoff,
                session=session,
                rate_limiter=self.rate_limiter,
            )
            if self.api_key
            else None
        )

    @classmethod
    def from_env(cls, **kwargs: Any) -> VworldClient:
        """Create an async client from ``VWORLD_API_KEY`` or ``VWORLD_KEY``."""

        return cls(**kwargs)

    @classmethod
    def from_env_file(
        cls,
        path: str | os.PathLike[str] = ".env",
        **kwargs: Any,
    ) -> VworldClient:
        """Create an async client from a local dotenv-style file."""

        values = _read_env_file(path)
        api_key = (
            kwargs.pop("api_key")
            if "api_key" in kwargs
            else values.get("VWORLD_API_KEY") or values.get("VWORLD_KEY")
        )
        domain = kwargs.pop("domain") if "domain" in kwargs else values.get("VWORLD_DOMAIN")
        return cls(api_key=api_key, domain=domain, **kwargs)

    async def __aenter__(self) -> VworldClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying async httpx client."""

        if self._http is not None:
            await self._http.aclose()

    def _require_http(self) -> _VworldHttp:
        if self._http is None:
            raise VworldAuthError("VWORLD_API_KEY is not set and api_key was not provided")
        return self._http

    def _with_domain(self, params: JsonObject, domain: str | None = None) -> JsonObject:
        return _with_domain_params(params, self.domain, domain)

    async def search(
        self,
        query: str,
        type: str | SearchType,
        *,
        category: SearchCategory | None = None,
        size: int = 10,
        page: int = 1,
        bbox: BBoxLike | None = None,
        crs: str | Crs = _DEFAULT_CRS,
        callback: str | None = None,
    ) -> JsonObject:
        """Call Search API 2.0 (``/req/search``) asynchronously."""

        params = _make_search_params(
            query,
            type,
            category=category,
            size=size,
            page=page,
            bbox=bbox,
            crs=crs,
            callback=callback,
        )
        payload = await self._require_http().get_json("/req/search", params)
        search_type = str(params["type"])
        fields = SEARCH_ITEM_FIELDS.get(search_type)
        if fields is not None:
            ok_result(payload, "/req/search", Mapping)
            check_schema_drift(
                response_items(payload),
                endpoint=f"/req/search type={search_type}",
                fields=fields,
                mode=self.schema_drift,
            )
        return payload

    async def search_place(self, query: str, **kwargs: Any) -> JsonObject:
        """Search places such as buildings, facilities, agencies, and stores."""

        return await self.search(query, "place", **kwargs)

    async def search_address(
        self,
        query: str,
        *,
        category: str | AddressCategory = AddressCategory.ROAD,
        **kwargs: Any,
    ) -> JsonObject:
        """Search road or parcel addresses asynchronously."""

        return await self.search(query, "address", category=category, **kwargs)

    async def search_district(
        self,
        query: str,
        *,
        category: str | DistrictCategory = DistrictCategory.LEVEL4,
        **kwargs: Any,
    ) -> JsonObject:
        """Search administrative districts asynchronously."""

        return await self.search(query, "district", category=category, **kwargs)

    async def search_road(self, query: str, **kwargs: Any) -> JsonObject:
        """Search road names asynchronously."""

        return await self.search(query, "road", **kwargs)

    async def get_coord(
        self,
        address: str,
        type: str | AddressType,
        *,
        refine: bool = True,
        simple: bool = False,
        crs: str | Crs = _DEFAULT_CRS,
        callback: str | None = None,
    ) -> JsonObject:
        """Convert an address to coordinates via Geocoder API 2.0 asynchronously."""

        params = _make_get_coord_params(
            address,
            type,
            refine=refine,
            simple=simple,
            crs=crs,
            callback=callback,
        )
        payload = await self._require_http().get_json("/req/address", params)
        result = ok_result(payload, "/req/address getcoord", Mapping)
        check_schema_drift(
            [result],
            endpoint="/req/address getcoord",
            fields=GETCOORD_RESULT_FIELDS,
            mode=self.schema_drift,
        )
        return payload

    async def geocode(
        self,
        address: str,
        type: str | AddressType = AddressType.ROAD,
        **kwargs: Any,
    ) -> JsonObject:
        """Alias for :meth:`get_coord`."""

        return await self.get_coord(address, type, **kwargs)

    async def get_address(
        self,
        point_value: PointLike,
        *,
        type: str | ReverseGeocodeType = ReverseGeocodeType.BOTH,
        zipcode: bool = True,
        simple: bool = False,
        crs: str | Crs = _DEFAULT_CRS,
        callback: str | None = None,
    ) -> JsonObject:
        """Convert coordinates to road and/or parcel addresses asynchronously."""

        params = _make_get_address_params(
            point_value,
            type=type,
            zipcode=zipcode,
            simple=simple,
            crs=crs,
            callback=callback,
        )
        payload = await self._require_http().get_json("/req/address", params)
        result = ok_result(payload, "/req/address getaddress", list)
        optional = set(GETADDRESS_STRUCTURE) | {"type"} if simple else set()
        if not zipcode:
            optional.add("zipcode")
        check_schema_drift(
            result,
            endpoint="/req/address getaddress",
            fields=GETADDRESS_RESULT_FIELDS,
            optional=optional,
            mode=self.schema_drift,
        )
        return payload

    async def reverse_geocode(self, point_value: PointLike, **kwargs: Any) -> JsonObject:
        """Alias for :meth:`get_address`."""

        return await self.get_address(point_value, **kwargs)

    async def reverse_geocode_latlon(self, lat: float, lon: float, **kwargs: Any) -> JsonObject:
        """WGS84 위도/경도 값을 비동기 좌표 주소 변환 API에 전달한다."""

        valid_lat = _require_lat(lat)
        valid_lon = _require_lon(lon)
        return await self.get_address((valid_lon, valid_lat), **kwargs)

    async def get_data_feature(
        self,
        data: str,
        *,
        geom_filter: str | None = None,
        attr_filter: StringList | None = None,
        columns: StringList | None = None,
        geometry: bool = True,
        attribute: bool = True,
        buffer: int | float | None = None,
        size: int = 10,
        page: int = 1,
        crs: str | Crs = _DEFAULT_CRS,
        callback: str | None = None,
        domain: str | None = None,
    ) -> JsonObject:
        """Query 2D Data API 2.0 features asynchronously."""

        params = self._with_domain(
            _make_data_feature_params(
                data,
                geom_filter=geom_filter,
                attr_filter=attr_filter,
                columns=columns,
                geometry=geometry,
                attribute=attribute,
                buffer=buffer,
                size=size,
                page=page,
                crs=crs,
                callback=callback,
            ),
            domain,
        )
        payload = await self._require_http().get_json("/req/data", params)
        ok_result(payload, "/req/data GetFeature", Mapping)
        optional = set()
        if not geometry:
            optional.add("geometry")
        if not attribute:
            optional.add("properties")
        check_schema_drift(
            response_items(payload),
            endpoint=f"/req/data GetFeature data={data}",
            fields=DATA_FEATURE_FIELDS,
            optional=optional,
            mode=self.schema_drift,
        )
        return payload

    async def get_data_feature_type(
        self,
        data: str,
        *,
        crs: str | Crs = _DEFAULT_CRS,
        callback: str | None = None,
        domain: str | None = None,
    ) -> JsonObject:
        """Call the documented ``GetFeatureType`` operation asynchronously."""

        params = self._with_domain(
            _make_data_feature_type_params(data, crs=crs, callback=callback),
            domain,
        )
        return await self._require_http().get_json("/req/data", params)

    async def wms_get_capabilities(
        self,
        *,
        version: str = "1.3.0",
        exceptions: str = "text/xml",
        domain: str | None = None,
    ) -> TextResponse:
        """Call WMS ``GetCapabilities`` asynchronously."""

        params = self._with_domain(
            {
                "SERVICE": "WMS",
                "REQUEST": "GetCapabilities",
                "VERSION": version,
                "EXCEPTIONS": exceptions,
            },
            domain,
        )
        text, content_type = await self._require_http().get_text("/req/wms", params)
        return TextResponse(text=text, content_type=content_type)

    def wms_get_map_url(self, *, domain: str | None = None, **kwargs: Any) -> str:
        """Build a WMS ``GetMap`` URL without fetching it."""

        params = self._with_domain(_make_wms_get_map_params(**kwargs), domain)
        return self._require_http().build_url("/req/wms", params)

    async def wms_get_map(self, *, domain: str | None = None, **kwargs: Any) -> BinaryResponse:
        """Call WMS ``GetMap`` asynchronously and return map image bytes."""

        params = self._with_domain(_make_wms_get_map_params(**kwargs), domain)
        content, content_type = await self._require_http().get_bytes("/req/wms", params)
        return BinaryResponse(content=content, content_type=content_type)

    async def wms_get_feature_info(
        self,
        *,
        layers: str | list[str] | tuple[str, ...],
        query_layers: str | list[str] | tuple[str, ...],
        bbox: BBoxLike,
        width: int,
        height: int,
        i: int,
        j: int,
        styles: str | list[str] | tuple[str, ...] | None = None,
        crs: str | Crs = _DEFAULT_OGC_CRS,
        info_format: str = "text/xml",
        feature_count: int | None = None,
        version: str = "1.3.0",
        domain: str | None = None,
    ) -> TextResponse:
        """Call WMS ``GetFeatureInfo`` asynchronously."""

        if width <= 0 or height <= 0:
            raise VworldInvalidParameterError("width and height must be positive")
        if i < 0 or j < 0:
            raise VworldInvalidParameterError("i and j must be non-negative")
        layers_csv = csv(layers)
        query_layers_csv = csv(query_layers)
        if not layers_csv or not layers_csv.strip():
            raise VworldInvalidParameterError("layers must not be empty")
        if not query_layers_csv or not query_layers_csv.strip():
            raise VworldInvalidParameterError("query_layers must not be empty")
        params = self._with_domain(
            {
                "SERVICE": "WMS",
                "REQUEST": "GetFeatureInfo",
                "VERSION": version,
                "LAYERS": layers_csv,
                "QUERY_LAYERS": query_layers_csv,
                "STYLES": csv(styles),
                "CRS": crs,
                "BBOX": bbox_param(bbox),
                "WIDTH": width,
                "HEIGHT": height,
                "I": i,
                "J": j,
                "INFO_FORMAT": info_format,
                "FEATURE_COUNT": feature_count,
            },
            domain,
        )
        text, content_type = await self._require_http().get_text("/req/wms", params)
        return TextResponse(text=text, content_type=content_type)

    async def wfs_get_capabilities(
        self,
        *,
        version: str = "1.1.0",
        exceptions: str = "text/xml",
        domain: str | None = None,
    ) -> TextResponse:
        """Call WFS ``GetCapabilities`` asynchronously."""

        params = self._with_domain(
            {
                "SERVICE": "WFS",
                "REQUEST": "GetCapabilities",
                "VERSION": version,
                "EXCEPTIONS": exceptions,
            },
            domain,
        )
        text, content_type = await self._require_http().get_text("/req/wfs", params)
        return TextResponse(text=text, content_type=content_type)

    async def wfs_describe_feature_type(
        self,
        type_name: str | list[str] | tuple[str, ...],
        *,
        version: str = "1.1.0",
        output_format: str | None = None,
        domain: str | None = None,
    ) -> TextResponse:
        """Call WFS ``DescribeFeatureType`` asynchronously."""

        type_name_csv = csv(type_name)
        if not type_name_csv or not type_name_csv.strip():
            raise VworldInvalidParameterError("type_name must not be empty")
        params = self._with_domain(
            {
                "SERVICE": "WFS",
                "REQUEST": "DescribeFeatureType",
                "VERSION": version,
                "TYPENAME": type_name_csv,
                "OUTPUTFORMAT": output_format,
            },
            domain,
        )
        text, content_type = await self._require_http().get_text("/req/wfs", params)
        return TextResponse(text=text, content_type=content_type)

    async def wfs_get_feature(
        self,
        type_name: str | list[str] | tuple[str, ...],
        *,
        bbox: BBoxLike | None = None,
        property_name: str | list[str] | tuple[str, ...] | None = None,
        max_features: int | None = None,
        srs_name: str | Crs = _DEFAULT_OGC_CRS,
        output: str = "GML2",
        exceptions: str = "text/xml",
        filter: str | None = None,
        version: str = "1.1.0",
        domain: str | None = None,
    ) -> TextResponse:
        """Call WFS ``GetFeature`` asynchronously."""

        if max_features is not None and max_features < 1:
            raise VworldInvalidParameterError("max_features must be at least 1")
        type_name_csv = csv(type_name)
        if not type_name_csv or not type_name_csv.strip():
            raise VworldInvalidParameterError("type_name must not be empty")
        params = self._with_domain(
            {
                "SERVICE": "WFS",
                "REQUEST": "GetFeature",
                "VERSION": version,
                "TYPENAME": type_name_csv,
                "BBOX": bbox_param(bbox),
                "PROPERTYNAME": csv(property_name),
                "MAXFEATURES": max_features,
                "SRSNAME": srs_name,
                "OUTPUT": output,
                "EXCEPTIONS": exceptions,
                "FILTER": filter,
            },
            domain,
        )
        text, content_type = await self._require_http().get_text("/req/wfs", params)
        return TextResponse(text=text, content_type=content_type)

    async def get_legend_graphic(
        self,
        layer: str,
        *,
        style: str | None = None,
        type: str | LegendType = LegendType.ALL,
        format: str | ImageFormat = ImageFormat.PNG,
    ) -> BinaryResponse:
        """Call Image API ``GetLegendGraphic`` asynchronously."""

        return await self._image_legend(
            "GetLegendGraphic",
            layer,
            style=style,
            type=type,
            format=format,
        )

    async def get_legend_style(
        self,
        layer: str,
        *,
        style: str | None = None,
        type: str | LegendType = LegendType.ALL,
        format: str | ImageFormat = ImageFormat.PNG,
    ) -> BinaryResponse:
        """Call Image API ``GetLegendStyle`` asynchronously."""

        return await self._image_legend(
            "GetLegendStyle",
            layer,
            style=style,
            type=type,
            format=format,
        )

    def legend_graphic_url(self, layer: str, **kwargs: Any) -> str:
        """Build a ``GetLegendGraphic`` URL without fetching it."""

        return self._require_http().build_url(
            "/req/image",
            _make_legend_params("GetLegendGraphic", layer, **kwargs),
        )

    def legend_style_url(self, layer: str, **kwargs: Any) -> str:
        """Build a ``GetLegendStyle`` URL without fetching it."""

        return self._require_http().build_url(
            "/req/image",
            _make_legend_params("GetLegendStyle", layer, **kwargs),
        )

    async def _image_legend(self, request: str, layer: str, **kwargs: Any) -> BinaryResponse:
        content, content_type = await self._require_http().get_bytes(
            "/req/image",
            _make_legend_params(request, layer, **kwargs),
        )
        return BinaryResponse(content=content, content_type=content_type)

    def static_map_url(self, **kwargs: Any) -> str:
        """Build a StaticMap ``GetMap`` URL without fetching it."""

        return self._require_http().build_url("/req/image", _make_static_map_params(**kwargs))

    async def static_map(self, **kwargs: Any) -> BinaryResponse:
        """Call StaticMap API 2.0 asynchronously and return image bytes."""

        content, content_type = await self._require_http().get_bytes(
            "/req/image",
            _make_static_map_params(**kwargs),
        )
        return BinaryResponse(content=content, content_type=content_type)

    async def static_map_latlon(self, lat: float, lon: float, **kwargs: Any) -> BinaryResponse:
        """WGS84 위도/경도 중심점으로 StaticMap을 비동기 호출한다."""

        valid_lat = _require_lat(lat)
        valid_lon = _require_lon(lon)
        return await self.static_map(center=(valid_lon, valid_lat), **kwargs)

    def static_map_latlon_url(self, lat: float, lon: float, **kwargs: Any) -> str:
        """WGS84 위도/경도 중심점으로 StaticMap URL을 만든다."""

        valid_lat = _require_lat(lat)
        valid_lon = _require_lon(lon)
        return self.static_map_url(center=(valid_lon, valid_lat), **kwargs)

    def wmts_tile_url(
        self,
        layer: str | TileLayer,
        tile_matrix: int,
        tile_row: int,
        tile_col: int,
        *,
        tile_type: str | None = None,
    ) -> str:
        """Build a WMTS GetTile URL."""

        layer_text = _normalize_tile_layer(layer)
        ext = tile_type or _TILE_EXTENSIONS[layer_text]
        _validate_tile(layer_text, tile_matrix, tile_row, tile_col, ext)
        return self._tile_url(
            "wmts",
            (layer_text, str(tile_matrix), str(tile_row), f"{tile_col}.{ext}"),
        )

    async def get_wmts_tile(self, *args: Any, **kwargs: Any) -> BinaryResponse:
        """Fetch a WMTS tile asynchronously."""

        return await self._fetch_absolute(self.wmts_tile_url(*args, **kwargs))

    def wmts_theme_tile_url(
        self,
        category: str,
        year: int | str,
        city: str,
        tile_matrix: int,
        tile_row: int,
        tile_col: int,
        *,
        tile_type: str = "png",
    ) -> str:
        """Build a WMTS overseas satellite theme tile URL."""

        safe_category = _validate_path_segment(category, "category")
        safe_year = _validate_path_segment(year, "year")
        safe_city = _validate_path_segment(city, "city")
        _validate_theme_tile(tile_matrix, tile_row, tile_col, tile_type)
        return self._tile_url(
            "wmts",
            (
                TileLayer.SATELLITE.value,
                "themes",
                safe_category,
                safe_year,
                safe_city,
                str(tile_matrix),
                str(tile_row),
                f"{tile_col}.{tile_type}",
            ),
        )

    async def get_wmts_theme_tile(self, *args: Any, **kwargs: Any) -> BinaryResponse:
        """Fetch a WMTS overseas satellite theme tile asynchronously."""

        return await self._fetch_absolute(self.wmts_theme_tile_url(*args, **kwargs))

    def overseas_satellite_tile_url(
        self,
        category: OverseasSatelliteCategory,
        year: int | str,
        city: str,
        z: int,
        x: int,
        y: int,
        *,
        format: OverseasSatelliteFormat = "png",
        endpoint: OverseasSatelliteEndpoint = "wmts",
        domain: str | None = None,
    ) -> str:
        """해외 위성영상 테마 36종(``cities``/``disaster``) 타일 URL을 생성합니다.

        - ``wmts`` (기본): ``/req/wmts/1.0.0/{key}/Satellite/themes/.../{z}/{x}/{y}.{ext}``
        - ``ogc-tiles``: ``/ogc/tiles/collections/{cat}_{year}_{city}/tiles/WebMercatorQuad/...``
        """

        safe_category, safe_year, safe_city, safe_format, safe_endpoint = (
            _normalize_overseas_satellite_args(category, year, city, format, endpoint)
        )
        max_zoom = VWORLD_OVERSEAS_SATELLITE_MAX_ZOOM[safe_category]
        validate_zoom(z, min_zoom=0, max_zoom=max_zoom)
        if x < 0 or y < 0:
            raise VworldInvalidParameterError("x and y must be non-negative")
        http = self._require_http()
        if safe_endpoint == "ogc-tiles":
            collection_id = (
                f"{safe_category}_{quote(safe_year, safe='')}_{quote(safe_city, safe='')}"
            )
            params = self._with_domain({"f": f"image/{safe_format}"}, domain)
            return http.build_url(
                f"/ogc/tiles/collections/{collection_id}/tiles/WebMercatorQuad/{z}/{y}/{x}",
                params,
            )
        return self._tile_url(
            "wmts",
            (
                TileLayer.SATELLITE.value,
                "themes",
                safe_category,
                safe_year,
                safe_city,
                str(z),
                str(x),
                f"{y}.{safe_format}",
            ),
        )

    async def get_overseas_satellite_tile(
        self,
        category: OverseasSatelliteCategory,
        year: int | str,
        city: str,
        z: int,
        x: int,
        y: int,
        *,
        format: OverseasSatelliteFormat = "png",
        endpoint: OverseasSatelliteEndpoint = "wmts",
        domain: str | None = None,
    ) -> BinaryResponse:
        """해외 위성영상 테마(``wmts`` 또는 ``ogc-tiles``) 타일을 비동기로 조회합니다."""

        url = self.overseas_satellite_tile_url(
            category,
            year,
            city,
            z,
            x,
            y,
            format=format,
            endpoint=endpoint,
            domain=domain,
        )
        if endpoint == "ogc-tiles":
            safe_category, safe_year, safe_city, safe_format, _ = (
                _normalize_overseas_satellite_args(category, year, city, format, endpoint)
            )
            collection_id = (
                f"{safe_category}_{quote(safe_year, safe='')}_{quote(safe_city, safe='')}"
            )
            params = self._with_domain({"f": f"image/{safe_format}"}, domain)
            content, content_type = await self._require_http().get_bytes(
                f"/ogc/tiles/collections/{collection_id}/tiles/WebMercatorQuad/{z}/{y}/{x}",
                params,
            )
            return BinaryResponse(content=content, content_type=content_type)
        return await self._fetch_absolute(url)

    def admin_boundary_url(
        self,
        level: AdminBoundaryLevel,
        *,
        source: AdminBoundarySource = "ogc",
        bbox: BBoxLike | None = None,
        codes: Sequence[str] | None = None,
        limit: int = 200,
        crs: str | Crs = _DEFAULT_CRS,
        page: int = 1,
        domain: str | None = None,
    ) -> str:
        """행정구역 경계(``sido``/``sigg``/``emd``/``ri``) 조회 URL을 생성합니다."""

        meta = get_admin_boundary_dataset(level)
        if source == "ogc":
            path, params = _make_admin_boundary_ogc_params(
                meta, bbox=bbox, codes=codes, limit=limit, crs=crs, page=page
            )
            return self._require_http().build_url(path, self._with_domain(params, domain))
        if source == "data-api":
            params = _make_admin_boundary_data_params(
                meta, bbox=bbox, codes=codes, limit=limit, crs=crs, page=page
            )
            return self._require_http().build_url("/req/data", self._with_domain(params, domain))
        raise VworldInvalidParameterError("source must be 'ogc' or 'data-api'")

    async def get_admin_boundaries(
        self,
        level: AdminBoundaryLevel,
        *,
        source: AdminBoundarySource = "ogc",
        bbox: BBoxLike | None = None,
        codes: Sequence[str] | None = None,
        limit: int = 200,
        crs: str | Crs = _DEFAULT_CRS,
        page: int = 1,
        domain: str | None = None,
    ) -> JsonObject:
        """행정구역 경계를 조회하고 ``maplibre-vworld-react`` 호환 GeoJSON으로 정규화합니다."""

        meta = get_admin_boundary_dataset(level)
        if source == "ogc":
            path, params = _make_admin_boundary_ogc_params(
                meta, bbox=bbox, codes=codes, limit=limit, crs=crs, page=page
            )
            raw = await self._require_http().get_json(
                path,
                self._with_domain(params, domain),
                require_vworld_envelope=False,
            )
            return normalize_admin_feature_collection(raw, meta.level)
        if source == "data-api":
            params = _make_admin_boundary_data_params(
                meta, bbox=bbox, codes=codes, limit=limit, crs=crs, page=page
            )
            try:
                raw = await self._require_http().get_json(
                    "/req/data",
                    self._with_domain(params, domain),
                )
            except VworldNoDataError:
                return {"type": "FeatureCollection", "features": []}
            return normalize_admin_feature_collection(raw, meta.level)
        raise VworldInvalidParameterError("source must be 'ogc' or 'data-api'")

    def wmts_capabilities_url(self) -> str:
        """Build the WMTS GetCapabilities URL."""

        return self._tile_url("wmts", ("WMTSCapabilities.xml",))

    async def get_wmts_capabilities(self) -> TextResponse:
        """Fetch WMTS capabilities XML asynchronously."""

        return await self._fetch_absolute_text(self.wmts_capabilities_url())

    def tms_resource_url(self) -> str:
        """Build the TMS TileMap resource URL."""

        return self._tile_url("tms", ())

    async def get_tms_resource(self) -> TextResponse:
        """Fetch the TMS TileMap resource XML asynchronously."""

        return await self._fetch_absolute_text(self.tms_resource_url())

    def tms_tile_url(
        self,
        tile_map: str | TileLayer,
        tile_matrix: int,
        tile_row: int,
        tile_col: int,
        *,
        tile_type: str | None = None,
    ) -> str:
        """Build a TMS tile URL."""

        layer_text = _normalize_tile_layer(tile_map)
        ext = tile_type or _TILE_EXTENSIONS[layer_text]
        _validate_tile(layer_text, tile_matrix, tile_row, tile_col, ext)
        return self._tile_url(
            "tms",
            (layer_text, str(tile_matrix), str(tile_row), f"{tile_col}.{ext}"),
        )

    async def get_tms_tile(self, *args: Any, **kwargs: Any) -> BinaryResponse:
        """Fetch a TMS tile asynchronously."""

        return await self._fetch_absolute(self.tms_tile_url(*args, **kwargs))

    def tms_theme_tile_url(
        self,
        category: str,
        year: int | str,
        city: str,
        tile_matrix: int,
        tile_row: int,
        tile_col: int,
        *,
        tile_type: str = "png",
    ) -> str:
        """Build a TMS overseas satellite theme tile URL."""

        safe_category = _validate_path_segment(category, "category")
        safe_year = _validate_path_segment(year, "year")
        safe_city = _validate_path_segment(city, "city")
        _validate_theme_tile(tile_matrix, tile_row, tile_col, tile_type)
        return self._tile_url(
            "tms",
            (
                TileLayer.SATELLITE.value,
                "themes",
                safe_category,
                safe_year,
                safe_city,
                str(tile_matrix),
                str(tile_row),
                f"{tile_col}.{tile_type}",
            ),
        )

    async def get_tms_theme_tile(self, *args: Any, **kwargs: Any) -> BinaryResponse:
        """Fetch a TMS overseas satellite theme tile asynchronously."""

        return await self._fetch_absolute(self.tms_theme_tile_url(*args, **kwargs))

    def _tile_url(self, service: str, parts: tuple[str, ...]) -> str:
        http = self._require_http()
        for part in parts:
            _validate_path_segment(part, "tile_path")
        encoded = "/".join(quote(part, safe=".") for part in parts)
        suffix = f"/{encoded}" if encoded else ""
        return f"{http.BASE_URL}/req/{service}/1.0.0/{quote(http.api_key, safe='')}{suffix}"

    async def _fetch_absolute(self, url: str) -> BinaryResponse:
        http = self._require_http()
        path = url.removeprefix(http.BASE_URL)
        content, content_type = await http.get_bytes(path, params={}, include_key=False)
        return BinaryResponse(content=content, content_type=content_type)

    async def _fetch_absolute_text(self, url: str) -> TextResponse:
        http = self._require_http()
        path = url.removeprefix(http.BASE_URL)
        text, content_type = await http.get_text(path, params={}, include_key=False)
        return TextResponse(text=text, content_type=content_type)

    def build_rest_url(self, path: str, params: dict[str, Any] | None = None) -> str:
        """Build an authenticated URL for an advanced VWorld REST request."""

        return self._require_http().build_url(path, clean_params(params or {}))

    async def iter_search_pages(
        self,
        query: str,
        type: str | SearchType,
        *,
        category: SearchCategory | None = None,
        size: int = 1000,
        start_page: int = 1,
        max_pages: int = 100,
        max_items: int | None = None,
        bbox: BBoxLike | None = None,
        crs: str | Crs = _DEFAULT_CRS,
        callback: str | None = None,
    ) -> AsyncIterator[JsonObject]:
        """VWorld ``response.page`` 메타데이터를 따라 Search API 페이지를 순회합니다."""

        async for payload in iter_vworld_pages(
            lambda page: self.search(
                query,
                type,
                category=category,
                size=size,
                page=page,
                bbox=bbox,
                crs=crs,
                callback=callback,
            ),
            start_page=start_page,
            max_pages=max_pages,
            max_items=max_items,
        ):
            yield payload

    async def iter_search_items(
        self,
        query: str,
        type: str | SearchType,
        *,
        category: SearchCategory | None = None,
        size: int = 1000,
        start_page: int = 1,
        max_pages: int = 100,
        max_items: int | None = None,
        bbox: BBoxLike | None = None,
        crs: str | Crs = _DEFAULT_CRS,
        callback: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Search API 결과 아이템을 여러 페이지에 걸쳐 순회합니다."""

        yielded = 0
        pages = self.iter_search_pages(
            query,
            type,
            category=category,
            size=size,
            start_page=start_page,
            max_pages=max_pages,
            max_items=max_items,
            bbox=bbox,
            crs=crs,
            callback=callback,
        )
        async for payload in pages:
            for item in response_items(payload):
                if max_items is not None and yielded >= max_items:
                    return
                yield item
                yielded += 1

    async def iter_data_feature_pages(
        self,
        data: str,
        *,
        geom_filter: str | None = None,
        attr_filter: StringList | None = None,
        columns: StringList | None = None,
        geometry: bool = True,
        attribute: bool = True,
        buffer: int | float | None = None,
        size: int = 1000,
        start_page: int = 1,
        max_pages: int = 100,
        max_items: int | None = None,
        crs: str | Crs = _DEFAULT_CRS,
        callback: str | None = None,
        domain: str | None = None,
    ) -> AsyncIterator[JsonObject]:
        """VWorld 페이지네이션을 따라 2D Data ``GetFeature`` 페이지를 순회합니다."""

        async for payload in iter_vworld_pages(
            lambda page: self.get_data_feature(
                data,
                geom_filter=geom_filter,
                attr_filter=attr_filter,
                columns=columns,
                geometry=geometry,
                attribute=attribute,
                buffer=buffer,
                size=size,
                page=page,
                crs=crs,
                callback=callback,
                domain=domain,
            ),
            start_page=start_page,
            max_pages=max_pages,
            max_items=max_items,
        ):
            yield payload

    async def iter_data_feature_items(
        self,
        data: str,
        *,
        geom_filter: str | None = None,
        attr_filter: StringList | None = None,
        columns: StringList | None = None,
        geometry: bool = True,
        attribute: bool = True,
        buffer: int | float | None = None,
        size: int = 1000,
        start_page: int = 1,
        max_pages: int = 100,
        max_items: int | None = None,
        crs: str | Crs = _DEFAULT_CRS,
        callback: str | None = None,
        domain: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """2D Data ``GetFeature`` 결과 아이템을 여러 페이지에 걸쳐 순회합니다."""

        yielded = 0
        pages = self.iter_data_feature_pages(
            data,
            geom_filter=geom_filter,
            attr_filter=attr_filter,
            columns=columns,
            geometry=geometry,
            attribute=attribute,
            buffer=buffer,
            size=size,
            start_page=start_page,
            max_pages=max_pages,
            max_items=max_items,
            crs=crs,
            callback=callback,
            domain=domain,
        )
        async for payload in pages:
            for item in response_items(payload):
                if max_items is not None and yielded >= max_items:
                    return
                yield item
                yielded += 1
