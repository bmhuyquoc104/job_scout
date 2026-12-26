"""The one retry policy for external sites, and a client for the job boards that reject clients
without a real browser TLS fingerprint. `request` also takes an httpx client."""

import asyncio
import logging
from collections.abc import Awaitable
from typing import Any, Protocol

from curl_cffi.requests import AsyncSession

from job_scout.core.errors import SourceRequestError

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3


def client(
    headers: dict[str, str] | None = None, timeout: float = 30, http_version: str | None = None
) -> AsyncSession:
    return AsyncSession(
        impersonate="chrome", timeout=timeout, headers=headers, http_version=http_version
    )


class _Http[R](Protocol):
    def request(self, method: str, url: str, /, **kwargs: Any) -> Awaitable[R]: ...


async def request[R](http: _Http[R], method: str, url: str, **kwargs: Any) -> R:
    """One request, retried on network errors, 429 and 5xx; any other failure is final."""
    for attempt in range(MAX_ATTEMPTS):
        try:
            response = await http.request(method, url, **kwargs)
            status = response.status_code
        except Exception as exc:  # curl_cffi and httpx raise their own transport errors
            response, status, error = None, 0, repr(exc)
        else:
            error = f"status {status}"
        if response is not None and status == 200:
            return response
        transient = status in (0, 429) or status >= 500
        if not transient or attempt == MAX_ATTEMPTS - 1:
            hint = " (blocked)" if status in (403, 429) else ""
            raise SourceRequestError(f"{url} failed: {error}{hint}", status)
        # A rate limit outlasts a network blip, so 429 waits much longer.
        wait = (30 if status == 429 else 2) * 2**attempt
        logger.warning("%s: %s, retrying in %ss", url, error, wait)
        await asyncio.sleep(wait)
    raise AssertionError("unreachable")
