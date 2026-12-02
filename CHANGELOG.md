# 변경 기록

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
