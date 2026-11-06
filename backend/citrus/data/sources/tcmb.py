"""Consumer prices (TÜİK TÜFE) as published by TCMB:
https://www.tcmb.gov.tr/wps/wcm/connect/TR/TCMB+TR/Main+Menu/Istatistikler/Enflasyon+Verileri/Tuketici+Fiyatlari

The page lists, per month since 2005, the annual and monthly % change. A price index is built by
chaining the monthly changes (ADR-0003); only ratios between months are ever used, so the index
level is arbitrary (first month = 100).
"""

import html
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from citrus.data.http import PoliteClient, SourceError

SOURCE = "tcmb"
URL = "https://www.tcmb.gov.tr/wps/wcm/connect/TR/TCMB+TR/Main+Menu/Istatistikler/Enflasyon+Verileri/Tuketici+Fiyatlari"
FILE_NAME = "tufe.html"
INDEX_SOURCE = "TÜİK TÜFE via TCMB (chained monthly % change)"

_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
_MONTH = re.compile(r"^(\d{2})-(\d{4})$")


@dataclass(frozen=True, slots=True)
class CpiChange:
    month: date  # first day of the month
    annual_pct: Decimal
    monthly_pct: Decimal


def parse_changes(data: bytes) -> list[CpiChange]:
    """Monthly rows, oldest first."""
    text = data.decode("utf-8", errors="replace")
    out: list[CpiChange] = []
    for row in _ROW.findall(text):
        cells = [html.unescape(_TAG.sub("", c)).replace("\xa0", " ").strip() for c in _CELL.findall(row)]
        if len(cells) < 3:
            continue
        m = _MONTH.match(cells[0])
        if m is None:
            continue
        out.append(
            CpiChange(
                month=date(int(m.group(2)), int(m.group(1)), 1),
                annual_pct=Decimal(cells[1].replace(",", ".")),
                monthly_pct=Decimal(cells[2].replace(",", ".")),
            )
        )
    if not out:
        raise SourceError("TCMB consumer prices: no monthly rows found (layout changed?)")
    out.sort(key=lambda c: c.month)
    return out


def chain_index(changes: list[CpiChange]) -> dict[date, Decimal]:
    """index[first] = 100; index[m] = index[m-1] * (1 + monthly% / 100). Months must be contiguous."""
    index: dict[date, Decimal] = {}
    prev: date | None = None
    level = Decimal(100)
    for c in changes:
        if prev is not None:
            expected = date(prev.year + (prev.month == 12), prev.month % 12 + 1, 1)
            if c.month != expected:
                raise SourceError(f"TCMB consumer prices: gap between {prev} and {c.month}")
            level = level * (Decimal(1) + c.monthly_pct / Decimal(100))
        index[c.month] = level.quantize(Decimal("0.0001"))
        prev = c.month
    return index


def annual_drift(changes: list[CpiChange], index: dict[date, Decimal]) -> list[tuple[date, Decimal]]:
    """Months where the chained 12-month change differs from the published annual change by more than
    0.5 percentage points (should not happen; flags a parsing or publication problem)."""
    out: list[tuple[date, Decimal]] = []
    for c in changes:
        year_ago = date(c.month.year - 1, c.month.month, 1)
        if year_ago not in index:
            continue
        chained = (index[c.month] / index[year_ago] - 1) * 100
        diff = abs(chained - c.annual_pct)
        if diff > Decimal("0.5"):
            out.append((c.month, diff.quantize(Decimal("0.01"))))
    return out


def fetch(client: PoliteClient) -> bytes:
    response = client.get(URL)
    parse_changes(response.content)  # fail early
    return response.content
