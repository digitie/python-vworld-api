from __future__ import annotations

from typing import Any


def place_item(item_id: str) -> dict[str, Any]:
    """Search ``type=place`` 항목 — 실제 응답의 키를 모두 싣는다(형식 변경 검사 통과)."""

    return {
        "id": item_id,
        "title": "",
        "category": "",
        "address": {"road": "", "parcel": ""},
        "point": {"x": "", "y": ""},
    }


def feature_item(item_id: str) -> dict[str, Any]:
    """2D Data ``GetFeature`` 항목(GeoJSON feature)."""

    return {"type": "Feature", "id": item_id, "geometry": None, "properties": {}}


GEOCODE_OK: dict[str, Any] = {
    "response": {
        "status": "OK",
        "result": {"crs": "EPSG:4326", "point": {"x": "127.1", "y": "37.4"}},
    }
}


REVERSE_OK: dict[str, Any] = {"response": {"status": "OK", "result": []}}


def feature_result(*features: dict[str, Any]) -> dict[str, Any]:
    """2D Data ``GetFeature`` 실제 응답 형태의 ``result`` — ``featureCollection.features``."""

    return {"featureCollection": {"type": "FeatureCollection", "features": list(features)}}


def remove_fields(obj: Any, exclude_fields: list[str]) -> Any:
    if isinstance(obj, dict):
        return {
            key: remove_fields(value, exclude_fields)
            for key, value in obj.items()
            if key not in exclude_fields
        }
    if isinstance(obj, list):
        return [remove_fields(value, exclude_fields) for value in obj]
    return obj


def assert_case(actual: Any, expected: Any, assertion: dict[str, Any]) -> None:
    mode = assertion.get("mode", "snapshot")
    if mode == "snapshot":
        exclude_fields = list(assertion.get("exclude_fields", []))
        assert remove_fields(actual, exclude_fields) == remove_fields(expected, exclude_fields)
    elif mode == "required_fields":
        for field in assertion.get("required_fields", []):
            assert _has_field(actual, str(field))
    elif mode == "schema_only":
        assert actual is not None
    else:
        raise ValueError(f"Unknown assertion mode: {mode}")


def _has_field(actual: Any, field: str) -> bool:
    current = actual
    for part in field.split("."):
        if not isinstance(current, dict) or part not in current:
            return False
        current = current[part]
    return True
