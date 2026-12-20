"""HTTP routing for Shikimori GraphQL and screenshot requests."""

from typing import Any

import httpx
from loguru import logger

_TIMEOUT = httpx.Timeout(30.0, connect=5.0)


class ShikimoriProxyClient(httpx.AsyncClient):
    """Try the primary proxy first and use the fallback on a transport failure."""

    def __init__(self, primary: str, fallback: str | None) -> None:
        super().__init__(proxy=primary, timeout=_TIMEOUT, verify=True, trust_env=False)
        self._fallback = (
            httpx.AsyncClient(proxy=fallback, timeout=_TIMEOUT, verify=True, trust_env=False)
            if fallback is not None
            else None
        )

    async def send(self, request: httpx.Request, **kwargs: Any) -> httpx.Response:
        """Send an HTTPS request. Shikimori uses replayable JSON POSTs and GETs."""
        if request.url.scheme != "https":
            raise httpx.UnsupportedProtocol("shikimori requests require https", request=request)
        try:
            return await super().send(request, **kwargs)
        except httpx.TransportError as error:
            if self._fallback is None:
                raise type(error)(
                    "shikimori primary proxy transport failed", request=request
                ) from None
            logger.warning(
                "Shikimori primary proxy transport failed ({exception_type}), trying fallback",
                exception_type=type(error).__name__,
            )
        try:
            return await self._fallback.send(request, **kwargs)
        except httpx.TransportError as error:
            raise type(error)(
                "shikimori fallback proxy transport failed", request=request
            ) from None

    async def aclose(self) -> None:
        """Close both connection pools."""
        try:
            await super().aclose()
        finally:
            if self._fallback is not None:
                await self._fallback.aclose()
