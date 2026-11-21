"""HTTP client for the Rust matching engine (`engine/`, loopback only; ADR-0009 M7.3/M7.4).

Used by the API (order intake and reads) and by `citrus settle` (the chain bridge and settlement).
The engine answers JSON with wide integers as decimal strings; this client returns that JSON as is.
"""

from typing import Any

import requests

from citrus.exchange.order import Order


class EngineError(RuntimeError):
    """The engine refused a request (`code` is its stable snake_case reason)."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.status = status
        self.code = code
        self.message = message


class EngineUnavailable(EngineError):
    """The engine is not running, does not answer in time, or stopped after a log failure."""

    def __init__(self, message: str) -> None:
        super().__init__(503, "engine_unavailable", message)


class EngineClient:
    def __init__(self, base_url: str, timeout: float = 2.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.http = requests.Session()

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self.http.request(method, self.base_url + path, timeout=self.timeout, **kwargs)
        except requests.RequestException as exc:
            raise EngineUnavailable(f"{self.base_url}: {exc.__class__.__name__}") from exc
        if response.status_code == 503:
            raise EngineUnavailable(response.text)
        if response.status_code >= 400:
            try:
                body = response.json()
                code, message = str(body.get("code")), str(body.get("message"))
            except ValueError:
                code, message = "engine_error", response.text
            raise EngineError(response.status_code, code, message)
        return response.json()

    # ------------------------------------------------------------------ commands

    def submit(self, command: dict[str, Any]) -> dict[str, Any]:
        """One command; returns `{seq, events}`. Raises EngineError with the reject code."""
        return self._request("POST", "/commands", json=command)

    def place_order(self, order: Order, signature: bytes) -> dict[str, Any]:
        message = order.message()
        message["trader"] = message["trader"].lower()
        return self.submit({"type": "place_order", "order": message, "signature": "0x" + signature.hex()})

    def cancel(self, order_hash: str) -> dict[str, Any]:
        return self.submit({"type": "cancel", "order_hash": order_hash})

    # ------------------------------------------------------------------ reads

    def state(self) -> dict[str, Any]:
        return self._request("GET", "/state")

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health")

    def order(self, order_hash: str) -> dict[str, Any] | None:
        try:
            return self._request("GET", f"/orders/{order_hash}")
        except EngineError as exc:
            if exc.status == 404:
                return None
            raise

    def orders(self, trader: str, *, open_only: bool = True) -> list[dict[str, Any]]:
        status = "open" if open_only else "all"
        return self._request("GET", "/orders", params={"trader": trader, "status": status})

    def book(self, lot_id: int, depth: int = 20) -> dict[str, Any] | None:
        try:
            return self._request("GET", f"/books/{lot_id}", params={"depth": depth})
        except EngineError as exc:
            if exc.status == 404:
                return None
            raise

    def fills(self, after: int | None = None, limit: int = 1_000) -> list[dict[str, Any]]:
        params: dict[str, int] = {"limit": limit}
        if after is not None:
            params["after"] = after
        return self._request("GET", "/fills", params=params)
