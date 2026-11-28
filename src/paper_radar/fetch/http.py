"""Small JSON transport for the metadata sources."""

from __future__ import annotations

import json
import math
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class SourceError(RuntimeError):
    """The source could not complete a request or returned an unusable response."""

    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status


def _retry_delay(value: str, attempt: int) -> float:
    if value.isdecimal():
        return float(value) if len(value) < 8 else math.inf
    if value:
        try:
            stamp = parsedate_to_datetime(value)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=UTC)
            return max(0.0, (stamp - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            pass
    return 2.0**attempt


class JsonClient:
    def __init__(self, source: str):
        self.source = source
        self._lock = Lock()
        self._last_request = -math.inf
        self._retry_at = -math.inf
        self._retry_status: int | None = None

    def get(
        self,
        url: str,
        params: dict[str, str | int],
        *,
        timeout: float,
        retries: int,
        interval: float,
        user_agent: str,
        bearer_token: str = "",
    ) -> dict:
        if not math.isfinite(timeout) or timeout <= 0 or not 0 <= retries <= 5:
            raise ValueError("Timeout must be positive and retries must be between 0 and 5")
        request = Request(
            f"{url}?{urlencode(params)}",
            headers={"User-Agent": user_agent, "Accept": "application/json"},
        )
        if bearer_token:
            request.add_unredirected_header("Authorization", f"Bearer {bearer_token}")
        for attempt in range(retries + 1):
            status = None
            delay = _retry_delay("", attempt)
            with self._lock:
                now = time.monotonic()
                wait = max(self._last_request + interval, self._retry_at) - now
                if wait > 30:
                    raise SourceError(
                        f"{self.source} requested a longer cooldown", status=self._retry_status
                    )
                if wait > 0:
                    time.sleep(wait)
                self._last_request = time.monotonic()
                try:
                    with urlopen(request, timeout=timeout) as response:
                        result = json.load(response)
                    if not isinstance(result, dict):
                        raise SourceError(f"{self.source} returned an unexpected JSON payload")
                    return result
                except HTTPError as error:
                    status = error.code
                    delay = _retry_delay(
                        error.headers.get("Retry-After", "") if error.headers else "", attempt
                    )
                    error.close()
                    message = f"{self.source} HTTP {status}"
                    if status in {429, 503}:
                        self._retry_at = time.monotonic() + delay
                        self._retry_status = status
                    retryable = status in {429, 500, 502, 503, 504}
                except (URLError, OSError, HTTPException):
                    message = f"{self.source} connection failed or timed out"
                    retryable = True
                except (ValueError, RecursionError):
                    raise SourceError(f"{self.source} returned invalid JSON") from None
            # Errors omit URLs and response bodies, which may contain credentials.
            if not retryable or attempt == retries or delay > 30:
                raise SourceError(message, status=status)
            time.sleep(delay)
        raise AssertionError("unreachable")
