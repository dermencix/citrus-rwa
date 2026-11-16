"""Keyset pagination for list endpoints (M2 review).

The response stays a JSON list; `limit` bounds it and `after` continues after the last row of the
previous page. When more rows exist the `X-Next-Cursor` header carries the cursor for the next
page; no header means this was the last page. Keyset (not offset): a page boundary does not move
when the indexer adds rows in between.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Query, Response, status

PAGE_DEFAULT = 200
PAGE_MAX = 1000
NEXT_CURSOR = "X-Next-Cursor"
UINT256_MAX = 2**256 - 1
UINT64_MAX = 2**64 - 1

# A uint256 id, or "block-logIndex" for event-ordered lists (trades).
CURSOR_PATTERN = r"^[0-9]{1,78}(-[0-9]{1,10})?$"


@dataclass
class Page:
    limit: int
    after: str | None
    response: Response

    def _bad(self) -> HTTPException:
        return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid cursor")

    def after_id(self) -> int | None:
        if self.after is None:
            return None
        if "-" in self.after or int(self.after) > UINT256_MAX:
            raise self._bad()
        return int(self.after)

    def after_event(self) -> tuple[int, int] | None:
        if self.after is None:
            return None
        block, sep, log_index = self.after.partition("-")
        if not sep or int(block) > UINT64_MAX or int(log_index) > 2**31 - 1:
            raise self._bad()
        return int(block), int(log_index)

    @property
    def fetch(self) -> int:
        """Rows to select: one more than the page, to know whether another page follows."""
        return self.limit + 1

    def take[T](self, rows: Sequence[T], cursor: Callable[[T], str]) -> list[T]:
        if len(rows) <= self.limit:
            return list(rows)
        kept = list(rows[: self.limit])
        self.response.headers[NEXT_CURSOR] = cursor(kept[-1])
        return kept


def page_params(
    response: Response,
    limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = PAGE_DEFAULT,
    after: Annotated[str | None, Query(pattern=CURSOR_PATTERN)] = None,
) -> Page:
    return Page(limit=limit, after=after, response=response)


PageDep = Annotated[Page, Depends(page_params)]
