# 변경 기록

## 2026-12-22 — Python 3.12 통일

- Python 기준을 3.12로 올렸다(`requires-python >=3.12`). 쓰는 앱이 모두 3.12다. CI도 3.12 하나로 돌린다. 공개 API와 해석 결과는 그대로다.

## 미출시 — 행정구역 선택 필터

- **Fixed**: 비어 있지 않은 `codes`에 유효한 문자열이 없으면 필터 없는 조회 대신 `VworldInvalidParameterError`를 낸다.
- 목록 대신 단일 문자열이나 바이트열을 넘기면 길이에 관계없이 거부한다.
- 숫자형 코드는 문자열로 강제 변환하지 않고 제외한다. 문자열 코드의 앞자리 0은 유지한다.

## 미출시 — 보안·계약 수정 및 `maplibre-vworld-react` 정렬

- **Security**: `build_rest_url`·`_build_url`·`_get`에서 상대 경로만 허용해 cross-origin API 키 유출을 차단하고, 기존 쿼리가 있는 경로에서 이중 `?`가 생기지 않도록 병합한다.
- **Security**: WMTS/TMS 테마 타일 URL 빌더에서 `.`, `..`, `/`, `\` 경로 세그먼트를 거부한다.
- **Security**: `DebugRun`의 `input`·요청/응답 헤더(`Cookie`/`Set-Cookie` 포함)·`endpoint` 마스킹을 보강하고, `redact_credentials_in_text`가 `/req/wmts/vector/...` 경로와 `apikey`/`api-key`/`auth-key`/`service-key`를 마스킹하도록 확장한다.
- **Added**: 해외 위성영상 테마 36종(`wmts`/`ogc-tiles`, `VWORLD_OVERSEAS_SATELLITE_MAX_ZOOM`, `overseas_satellite_tile_url_template`, `VworldClient.overseas_satellite_tile_url`, `VworldClient.get_overseas_satellite_tile`)을 추가한다.
- **Added**: Track B 행정구역 경계(`ADMIN_BOUNDARY_DATASETS`, `resolve_admin_level_for_zoom`, `sanitize_admin_codes`, `normalize_admin_feature_collection`, `VworldClient.admin_boundary_url`, `VworldClient.get_admin_boundaries`)를 추가해 `maplibre-vworld-react` `<AdminBoundaryLayer>`와 직접 호환되는 GeoJSON을 반환한다.
- **Added**: 시크릿 게이트 라이브 E2E 워크플로(`.github/workflows/live-e2e.yml`)를 추가하고 `tests/test_live_api.py` 커버리지를 확장한다.
- **Fixed**: REST JSON 메서드의 JSONP `callback` 언래핑, `iter_pages`의 단조 증가 페이지 검증 및 `VworldNoDataError` 정상 종료, `*_latlon` WGS84 범위 검증, `VworldInvalidParameterError(VworldError, ValueError)` 계층 통일, `make_cache_key`의 Pydantic 모델/`set` 지원, `request_params_from_url`의 중복 키 보존, `.env` UTF-8 BOM/`export ` 처리, 바이너리 이미지 `.text` 디코딩 생략, `httpx.TooManyRedirects` 즉시 실패 처리를 적용한다.

## 미출시 — 형식 변경 감지

- Search·Geocoder(`getcoord`·`getaddress`)·2D Data `GetFeature` 응답의 항목 키를 고정 표로
  검사한다. 응답 항목 전체에서 기대 키가 사라지면 `VworldSchemaDriftError`
  (`VworldServerError` 하위, `endpoint`·`missing`·`unknown_keys`, 값은 싣지 않음)를 낸다.
  값이 빈 키·희소 키·새 키는 정상이다. 기본은 실패이고 `VworldClient(schema_drift="warn")`은
  `VworldSchemaDriftWarning`만 낸다. 2026-12-02 실제 응답 10종을
  `tests/data/live_2026-12-02/`에 오프라인 표본으로 둔다.
- **수정**: `response_items()`·`iter_data_feature_items()`가 2D Data `GetFeature` 응답의
  `result.featureCollection.features`를 읽는다. 예전에는 `result.items`만 찾아 실제 응답에서
  항목을 하나도 돌려주지 않았다.
- REST JSON 응답에 `response`가 없거나 `status`가 없거나 처음 보는 값이면, 또는 `OK`인데
  `result`가 없으면 정상 응답으로 돌려주지 않고 `VworldServerError`를 낸다.
- `response.result`의 컨테이너 형태(object/list)가 기대와 다르면 검사를 건너뛰지 않고
  `VworldServerError`를 낸다. 형식 변경은 `vworld` logger에도 매번 WARNING으로 남긴다.
- GitHub Actions CI(`.github/workflows/ci.yml`, `permissions: contents: read`, ruff 0.17.6·
  mypy 2.4.1 고정)를 추가한다 — ruff·mypy(Python 3.11)와
  pytest(`-m "not live"`, Python 3.10~3.13). python-krex-api와 같은 형태다. 이를 위해 기존
  `metadata.py`의 `RUF036`(타입 합집합에서 `None` 위치)을 고쳤다.

## 미출시 — 호환성 변경

동기 VworldClient와 Async 접두사 클라이언트를 native async VworldClient 하나로 통합했다. 호출은 await, 페이지는 async for, 종료는 async with/aclose를 사용한다. max_rps/rate_limiter와 공통 AsyncTokenBucket을 공개한다. debug/UI·예제를 전환하고 동시 응답 수집과 주입 세션 수명을 보장한다.

## 0.1.0

- 초기 `python-vworld-api` package 추가.
- VWorld Search, Geocoder, 2D Data, WMS/WFS, Legend, StaticMap, WMTS, TMS wrapper 추가.
- 공식 2D Data API 2.0 catalog 158개 service ID 추가.
- Parameter normalization, HTTP error mapping, endpoint query construction, image/tile URL generation, catalog integrity를 확인하는 offline test 추가.
- 실제 VWorld server 검증을 위한 opt-in live smoke test 추가.
- `VworldClient.from_env_file()`을 통한 local `.env` loading 추가.
- 공개 enum, typed coordinate model, 공식 StaticMap/Image enum value, typed external usage를 위한 explicit domain override handling 추가.
- 공개 value/response model을 frozen Pydantic v2 model로 전환하고 기존 constructor와 validation exception을 보존.
- 내부 HTTP helper repr에서 API key를 숨김.
- 이후 유지보수를 위한 README와 implementation note 추가.
- `python-kraddr-base`를 런타임 의존성이나 공개 입력 계약으로 사용하지 않도록 경계 테스트와 문서를 추가하고, 위경도 편의 함수는 값 객체를 만들지 않고 기본 좌표로 요청을 조립하도록 정리.
