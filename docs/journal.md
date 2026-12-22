# 작업 기록

## 2026-12-22 — Python 3.12 통일

- 소유자 결정으로 모든 저장소의 Python 기준을 3.12로 맞췄다. `requires-python`, ruff·mypy 기준, CI를 바꾸고 여러 버전 반복을 없앴다.
- 새 ruff 기준이 요구한 제네릭 표기만 고쳤다. 공개 API와 동작은 그대로다. 다음 단계는 3.14 이전이다.

## 2026-12-20 — 선택 경계 조회 검증

검토 C에서 보고된 빈 문자열과 빈 바이트열도 단일 값으로 거부하도록 회귀 시험을 추가했다.
검토 D의 혼합 목록과 선행 0을 확인하고 잘못된 선택은 전송 횟수가 0임을 명시적으로 검증했다.

OGC와 2D Data의 URL 및 비동기 조회에서 잘못된 코드가 전체 조회로 바뀌는 문제를 재현하고 차단했다. 오프라인 246건, 라이브 7건, Ruff, mypy, compileall을 통과했다. 별도 시군구 조회에서 간헐적인 `INCORRECT_KEY` 응답 뒤 두 경로 모두 11110 한 건을 확인했다. 기본·위성·하이브리드·백지도·야간 타일은 모두 실제 이미지로 응답했다.

## 2026-12-20 — 보안·계약 감사 수정 및 maplibre-vworld-react PR #38 정렬

- 보안·마스킹 강화: `build_rest_url`/`_build_url`/`_get`의 cross-origin URL 차단 및 이중 `?` 쿼리 병합 수정, WMTS/TMS 테마 타일 경로 세그먼트 traversal 차단, `DebugRun`의 `input`/헤더/`Cookie`/`Set-Cookie`/`endpoint` 마스킹 보강, `redact_credentials_in_text`의 벡터 타일 경로(`/req/wmts/vector/...`) 및 `apikey`/`api-key`/`auth-key`/`service-key` 마스킹 확장.
- 계약·엣지케이스 수정: JSONP `callback` 언래핑, `iter_pages`의 단조 증가 페이지 검증 및 `VworldNoDataError` 정상 종료, `*_latlon` WGS84 범위 검증, `VworldInvalidParameterError(VworldError, ValueError)` 계층 통일, `make_cache_key`의 Pydantic 모델/`set` 지원, `request_params_from_url`의 중복 키 보존, `.env` UTF-8 BOM/`export ` 처리, 바이너리 이미지 `.text` 디코딩 생략, `TooManyRedirects` 즉시 실패, Windows `ZoneInfo("Asia/Seoul")` 폴백 추가.
- `maplibre-vworld-react` 정렬 기능 추가: 해외 위성영상 테마(`wmts`/`ogc-tiles`, `VWORLD_OVERSEAS_SATELLITE_MAX_ZOOM`, `overseas_satellite_tile_url_template`, `overseas_satellite_tile_url`, `get_overseas_satellite_tile`) 및 Track B 행정구역 경계(`src/vworld/admin_boundary.py`, `ADMIN_BOUNDARY_DATASETS`, `resolve_admin_level_for_zoom`, `sanitize_admin_codes`, `normalize_admin_feature_collection`, `admin_boundary_url`, `get_admin_boundaries`).
- 라이브 E2E 테스트 보강(`VworldSchemaDriftError` 숨김 방지, 검색 4종/지오코더/타일/해외위성/행정경계/디버그 마스킹 검증) 및 시크릿 게이트 워크플로(`.github/workflows/live-e2e.yml`) 추가.

## 2026-09-14 — async-only와 공통 TPS

native async 클라이언트 통합, 페이지·디버그·UI 전환, 공통 버킷과 리다이렉트 과금, 취소·소유권·디버그 동시성 검증을 추가했다. 독립 리뷰와 live 결과는 별도 검증 문서에 기록한다.

역시간순으로 작업 내용을 기록한다.

## 2026-05-28

- `python-kraddr-base`를 런타임 의존성이나 소스 수준 DTO 계약으로 쓰지 않도록 `tests/test_dependency_boundaries.py`를 추가했다.
- `reverse_geocode_latlon`, `static_map_latlon`, `static_map_latlon_url`의 동기/비동기 구현이 `LatLon` 값 객체를 중간에 만들지 않고 `(lon, lat)` 기본 튜플로 요청 파라미터를 조립하게 정리했다.
- README, `docs/api-coverage.md`, `docs/repeated-mistakes.md`에 `PlaceCoordinate`/`Address` 같은 외부 DTO를 공개 입력으로 받지 않는 경계를 명시했다.

## 2025-05-23

- 코드 리뷰 보고서 작성 (Critical 2, Major 10, Minor 27, Suggestion 17)
- fixture_writer `parsed`/`processed` 필드에 `redact_sensitive()` 적용 (C-1)
- history_store에 `redact_sensitive()` 적용 + 동일 초 파일 덮어쓰기 방지 (M-5)
- HttpxMock teardown 시 미소비 라우트 검증 추가 (C-2)
- VworldClient/AsyncVworldClient validation·param 로직을 모듈 레벨 `_make_*_params()` 함수로 추출 (M-2)
- AsyncVworldClient 테스트 8건 추가 (search_address, search_district, search_road, reverse_geocode, reverse_geocode_latlon, get_data_feature_type, wms_get_capabilities, wfs_get_feature)
- iter_data_feature_items 테스트 추가 (M-3)
- debug 모듈 테스트 6건 추가 (M-8)
- close/context manager, metadata 변환, HTTP close 테스트 추가
- test_pagination 조건부 assertion을 개별 테스트로 분리
- docs/debug-ui.md, docs/testing.md 마스킹 범위 설명 정정 (M-4)
- pyproject.toml: project.urls 추가, 작성자 email 추가, Python 3.14 classifier 제거
- WSL 문서 절대 경로를 플레이스홀더로 교체
- app.py: 미사용 Environment 셀렉트박스 제거, 탭 간 에러 전파 처리
- fixture_writer URL redaction 패턴에 access_token/refresh_token 추가
- python-kraddr-geo 개발 방식 도입: AGENTS.md 강화, SKILL.md 에이전트 매뉴얼화, resume.md·journal.md·tasks.md·decisions.md 추가, ruff 규칙 확대
