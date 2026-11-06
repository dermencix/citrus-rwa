"""Polite HTTP access to public data sources: one session, a fixed delay between requests, retries
with backoff on transient errors. The session and the sleep function are injectable for tests."""

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

import requests

from citrus.config import Settings


class SourceError(RuntimeError):
    """The source answered, but not in the shape we expect (layout changed, server error, ...)."""


class HttpResponse(Protocol):
    status_code: int
    content: bytes
    headers: Mapping[str, str]

    @property
    def text(self) -> str: ...

    def json(self) -> Any: ...


class HttpSession(Protocol):
    # Returns a requests.Response-like object (see HttpResponse); typed Any so that both
    # requests.Session and test doubles satisfy the protocol.
    def get(self, url: str, **kwargs: Any) -> Any: ...

    def post(self, url: str, **kwargs: Any) -> Any: ...


RETRIES = 3


@dataclass
class PoliteClient:
    """Wraps a requests-like session. Every request waits `delay` seconds after the previous one."""

    session: HttpSession
    delay: float
    timeout: float
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    requests_made: int = 0
    _last: float | None = field(default=None, repr=False)

    def request(self, method: str, url: str, **kwargs: Any) -> HttpResponse:
        last_error: Exception | None = None
        for attempt in range(RETRIES):
            self._wait()
            try:
                send = self.session.get if method == "GET" else self.session.post
                response = send(url, timeout=self.timeout, **kwargs)
            except requests.RequestException as exc:  # network trouble: back off and retry
                last_error = exc
                self.sleep(self.delay * 2 ** (attempt + 1))
                continue
            finally:
                self.requests_made += 1
                self._last = self.clock()
            if response.status_code >= 500:
                last_error = SourceError(f"{method} {url}: HTTP {response.status_code}")
                self.sleep(self.delay * 2 ** (attempt + 1))
                continue
            if response.status_code >= 400:
                raise SourceError(f"{method} {url}: HTTP {response.status_code}")
            return response
        raise SourceError(f"{method} {url}: gave up after {RETRIES} attempts ({last_error})")

    def get(self, url: str, **kwargs: Any) -> HttpResponse:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> HttpResponse:
        return self.request("POST", url, **kwargs)

    def _wait(self) -> None:
        if self._last is None:
            return
        remaining = self.delay - (self.clock() - self._last)
        if remaining > 0:
            self.sleep(remaining)


def make_client(settings: Settings) -> PoliteClient:
    session = requests.Session()
    session.headers["User-Agent"] = settings.http_user_agent
    return PoliteClient(
        session=session, delay=settings.http_delay_seconds, timeout=settings.http_timeout_seconds
    )
