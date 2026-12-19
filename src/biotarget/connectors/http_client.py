"""Shared async HTTP client helper with Windows/cross-platform certifi SSL support."""

from __future__ import annotations

import asyncio
import ssl

import certifi
import httpx

DEFAULT_HEADERS = {
    "User-Agent": "BioTarget-DeepResearch/0.1 (https://github.com/zhyzhaogit/biotarget-deepresearch)",
    "Accept": "application/json",
}


def build_ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=certifi.where())


def create_async_client(timeout_seconds: float = 25.0) -> httpx.AsyncClient:
    effective_timeout = min(timeout_seconds, 15.0)
    return httpx.AsyncClient(
        timeout=httpx.Timeout(effective_timeout, connect=8.0),
        headers=DEFAULT_HEADERS,
        verify=build_ssl_context(),
        follow_redirects=True,
    )


async def request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    max_retries: int = 1,
    **kwargs,
) -> httpx.Response:
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            resp = await client.request(method, url, **kwargs)
            if resp.status_code in (429, 502, 503, 504) and attempt < max_retries:
                await asyncio.sleep(0.8 * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp
        except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
            last_exc = exc
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500 and exc.response.status_code != 429:
                raise
            if attempt < max_retries:
                await asyncio.sleep(0.8 * (attempt + 1))
                continue
            raise
    assert last_exc is not None
    raise last_exc
