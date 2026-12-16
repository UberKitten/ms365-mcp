"""Async Microsoft Graph HTTP client with retry, pagination, and JSON-batch helpers."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any, Self

import httpx

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Mapping
    from typing import TypedDict, Unpack

    from .auth import TokenProvider

    class _RequestOptions(TypedDict, total=False):
        params: Mapping[str, str | int | bool | None] | None
        json: object | None
        headers: Mapping[str, str] | None
        expect_json: bool


_LOG = logging.getLogger(__name__)

GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"
BATCH_URL = f"{GRAPH_BASE_URL}/$batch"
BATCH_MAX_REQUESTS = 20

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_DEFAULT_RETRIES = 3
_DEFAULT_TIMEOUT_SECONDS = 60.0


class GraphError(RuntimeError):
    """Raised when Graph returns a non-2xx status after retries."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        request_id: str | None = None,
        client_request_id: str | None = None,
        body: object | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.request_id = request_id
        self.client_request_id = client_request_id
        self.body = body


class GraphClient:
    """Thin async wrapper around ``httpx.AsyncClient`` for Microsoft Graph.

    Use as an async context manager::

        async with GraphClient(token_provider) as client:
            data = await client.get("/users/{upn}/messages")
    """

    def __init__(
        self,
        token_provider: TokenProvider,
        *,
        timeout: float = _DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = _DEFAULT_RETRIES,
    ) -> None:
        self._token_provider = token_provider
        self._max_retries = max_retries
        self._http = httpx.AsyncClient(
            base_url=GRAPH_BASE_URL,
            timeout=timeout,
            headers={"Accept": "application/json"},
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying HTTP client."""
        await self._http.aclose()

    # ------------------------------------------------------------------ core
    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str | int | bool | None] | None = None,
        json: object | None = None,
        headers: Mapping[str, str] | None = None,
        expect_json: bool = True,
    ) -> Any:  # ruff: ignore[any-type] - graph JSON is dict[str, Any] by nature
        """Issue a Graph request with retry and return parsed JSON (or raw bytes if ``expect_json`` is False)."""
        last_exc: Exception | None = None
        for attempt in range(self._max_retries):
            token = await self._token_provider.get_token()
            request_headers = {
                "Authorization": f"Bearer {token}",
                **({} if headers is None else dict(headers)),
            }
            if json is not None and "Content-Type" not in request_headers:
                request_headers["Content-Type"] = "application/json"

            cleaned_params = None if params is None else {k: v for k, v in params.items() if v is not None}

            try:
                response = await self._http.request(
                    method,
                    path if path.startswith("http") else _ensure_leading_slash(path),
                    params=cleaned_params,
                    json=json,
                    headers=request_headers,
                )
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt + 1 >= self._max_retries:
                    raise GraphError(f"HTTP transport error: {exc}") from exc
                await asyncio.sleep(_backoff_delay(attempt))
                continue

            if response.status_code in _RETRYABLE_STATUS_CODES and attempt + 1 < self._max_retries:
                delay = _retry_after_seconds(response, attempt)
                _LOG.warning(
                    "Graph %s %s returned %d, retrying in %.1fs (attempt %d/%d)",
                    method,
                    path,
                    response.status_code,
                    delay,
                    attempt + 1,
                    self._max_retries,
                )
                await asyncio.sleep(delay)
                continue

            if response.status_code >= 400:
                raise _build_graph_error(response)

            if not expect_json:
                return response.content
            if not response.content:
                return None
            return response.json()

        # Should be unreachable — loop either returns or raises.
        raise GraphError("retries exhausted") from last_exc

    # ----------------------------------------------------------- convenience
    async def get(self, path: str, **kw: Unpack[_RequestOptions]) -> Any:  # ruff: ignore[any-type]
        return await self.request("GET", path, **kw)

    async def post(self, path: str, **kw: Unpack[_RequestOptions]) -> Any:  # ruff: ignore[any-type]
        return await self.request("POST", path, **kw)

    async def patch(self, path: str, **kw: Unpack[_RequestOptions]) -> Any:  # ruff: ignore[any-type]
        return await self.request("PATCH", path, **kw)

    async def put(self, path: str, **kw: Unpack[_RequestOptions]) -> Any:  # ruff: ignore[any-type]
        return await self.request("PUT", path, **kw)

    async def delete(self, path: str, **kw: Unpack[_RequestOptions]) -> Any:  # ruff: ignore[any-type]
        return await self.request("DELETE", path, **kw)

    # ---------------------------------------------------------- pagination
    async def paginate(
        self,
        path: str,
        *,
        params: Mapping[str, str | int | bool | None] | None = None,
        max_pages: int | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield each ``value`` element across all pages following ``@odata.nextLink``.

        Args:
            path: Initial Graph path (e.g. ``"/users/x/messages"``).
            params: Initial query parameters; ignored after the first page (next link
                contains all needed params).
            max_pages: Optional cap on pages fetched.
        """
        next_url: str | None = path
        first = True
        pages = 0
        while next_url is not None:
            if max_pages is not None and pages >= max_pages:
                return
            payload = await self.get(next_url, params=params if first else None)
            first = False
            pages += 1
            if not isinstance(payload, dict):
                return
            value_obj = payload.get("value")
            if isinstance(value_obj, list):
                for item in value_obj:
                    if isinstance(item, dict):
                        yield item
            link = payload.get("@odata.nextLink")
            next_url = link if isinstance(link, str) else None

    async def collect(
        self,
        path: str,
        *,
        params: Mapping[str, str | int | bool | None] | None = None,
        max_items: int | None = None,
        max_pages: int | None = None,
    ) -> list[dict[str, Any]]:
        """Collect paginated results into a single list, bounded by ``max_items``."""
        out: list[dict[str, Any]] = []
        async for item in self.paginate(path, params=params, max_pages=max_pages):
            out.append(item)
            if max_items is not None and len(out) >= max_items:
                break
        return out

    # ------------------------------------------------------------- batching
    async def batch(self, requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Dispatch a list of Graph sub-requests via the ``$batch`` endpoint.

        Each request is a dict with ``id``, ``method``, ``url`` (relative, no host),
        optional ``headers`` and ``body``. The returned list contains one response
        per sub-request, with ``id``, ``status``, optional ``headers``, and ``body``.

        The function chunks transparently into ``BATCH_MAX_REQUESTS``-sized groups
        and dispatches the chunks concurrently. Outlook server-side concurrency
        limits still apply; for write-heavy workloads on the same mailbox, Outlook
        runs at most four requests in parallel.
        """
        if not requests:
            return []

        chunks = [requests[i : i + BATCH_MAX_REQUESTS] for i in range(0, len(requests), BATCH_MAX_REQUESTS)]
        chunk_results = await asyncio.gather(*(self._send_batch_chunk(c) for c in chunks))
        merged: list[dict[str, Any]] = []
        for chunk in chunk_results:
            merged.extend(chunk)
        return merged

    async def _send_batch_chunk(self, chunk: list[dict[str, Any]]) -> list[dict[str, Any]]:
        payload = await self.post("/$batch", json={"requests": chunk})
        if not isinstance(payload, dict):
            return []
        responses = payload.get("responses")
        if not isinstance(responses, list):
            return []
        return [r for r in responses if isinstance(r, dict)]


# ------------------------------------------------------------------ helpers
def _ensure_leading_slash(path: str) -> str:
    return path if path.startswith("/") else f"/{path}"


def _backoff_delay(attempt: int) -> float:
    """Exponential backoff: 1s, 2s, 4s."""
    return min(2.0**attempt, 30.0)


def _retry_after_seconds(response: httpx.Response, attempt: int) -> float:
    header = response.headers.get("Retry-After")
    if header:
        try:
            return float(header)
        except ValueError:
            return _backoff_delay(attempt)
    return _backoff_delay(attempt)


def _build_graph_error(response: httpx.Response) -> GraphError:
    request_id = response.headers.get("request-id")
    client_request_id = response.headers.get("client-request-id")
    body: object
    try:
        body = response.json()
    except (ValueError, UnicodeDecodeError):
        body = response.text

    message_parts: list[str] = [f"Graph {response.status_code} on {response.request.method} {response.request.url}"]
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            code = err.get("code")
            msg = err.get("message")
            if code:
                message_parts.append(f"code={code}")
            if msg:
                message_parts.append(f"message={msg}")
    if request_id:
        message_parts.append(f"request-id={request_id}")
    if client_request_id:
        message_parts.append(f"client-request-id={client_request_id}")
    return GraphError(
        " | ".join(message_parts),
        status_code=response.status_code,
        request_id=request_id,
        client_request_id=client_request_id,
        body=body,
    )
