"""vworld 예외 계층."""

from __future__ import annotations

from collections.abc import Mapping


class VworldError(Exception):
    """모든 vworld 예외의 기준 클래스."""


class VworldAuthError(VworldError):
    """Authentication or key-domain mismatch error."""


class VworldRateLimitError(VworldError):
    """Daily or service quota exceeded."""


class VworldInvalidParameterError(VworldError, ValueError):
    """Invalid parameter detected before sending the HTTP request."""


class VworldNoDataError(VworldError):
    """Raised when strict no-data handling is enabled and VWorld returns NOT_FOUND."""


class VworldServerError(VworldError):
    """VWorld server, parse, or unexpected response error."""


class VworldSchemaDriftError(VworldServerError):
    """원천 응답 형식이 바뀌었다 — 기대 키가 응답 항목 전체에서 사라졌다.

    값이 빈 것(``""``·null)은 정상이다. 키 자체가 응답의 **모든** 항목에서 없을 때만 낸다.
    메시지·속성에는 키 이름만 싣고 값은 싣지 않는다.
    """

    def __init__(
        self,
        endpoint: str,
        missing: Mapping[str, tuple[str, ...]],
        unknown_keys: tuple[str, ...] = (),
    ) -> None:
        self.endpoint = endpoint
        self.missing: dict[str, tuple[str, ...]] = dict(missing)
        self.unknown_keys = tuple(unknown_keys)
        fields = ", ".join(
            f"{name}({'|'.join(aliases)})" for name, aliases in sorted(self.missing.items())
        )
        message = f"{endpoint}: response schema drift - missing keys for {fields}"
        if self.unknown_keys:
            message += f"; unrecognized keys: {', '.join(self.unknown_keys)}"
        super().__init__(message)

    def __reduce__(
        self,
    ) -> tuple[
        type[VworldSchemaDriftError],
        tuple[str, dict[str, tuple[str, ...]], tuple[str, ...]],
    ]:
        return (self.__class__, (self.endpoint, self.missing, self.unknown_keys))


class VworldNetworkError(VworldError):
    """Network timeout or connection error."""
