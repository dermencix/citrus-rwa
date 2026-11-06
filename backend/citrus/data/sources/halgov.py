"""Ticaret Bakanlığı HKS daily price bulletin — https://www.hal.gov.tr/Sayfalar/FiyatDetaylari.aspx

Each bulletin (dated D) lists, per product / variety ("cins") / production kind, the average price
and traded volume of the trades reported to HKS on D-1. The page is an ASP.NET form: pick a date
with "Fiyat Bul", then "Excel'e Çıkar" (all pages) returns the whole table as a UTF-16 HTML file.
History starts in mid-2017; earlier dates return an empty table.
"""

import html
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from citrus.data.http import PoliteClient, SourceError

SOURCE = "halgov"
URL = "https://www.hal.gov.tr/Sayfalar/FiyatDetaylari.aspx"
FIRST_DAY = date(2017, 6, 1)

# Products kept in the database: citrus and pomegranate (the scenario's crops). Matched on the
# product name prefix; "LİMON OTU" (lemongrass) is not a lemon.
PRODUCT_PREFIXES = ("PORTAKAL", "MANDALİNA", "LİMON", "NAR", "GREYFURT")
EXCLUDED_PRODUCTS = ("LİMON OTU",)

KINDS = {
    "Geleneksel(Konvansiyonel)": "conventional",
    "İyi Tarım": "good_practice",
    "Organik Tarım": "organic",
}


@dataclass(frozen=True, slots=True)
class HalgovRow:
    product: str
    variety: str
    kind: str
    avg_price: Decimal
    volume: Decimal
    unit: str


@dataclass(frozen=True, slots=True)
class Bulletin:
    bulletin_date: date
    trade_date: date
    rows: list[HalgovRow]


# ---------------------------------------------------------------------------- parsing

_BANNER = re.compile(r"Bülten Tarihi\s*:\s*(\d{1,2}\.\d{1,2}\.\d{4})\s*\((\d{1,2}\.\d{1,2}\.\d{4}) Tarihli")
_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")


def parse_tr_number(text: str) -> Decimal:
    """Turkish number format: "1.437,28" -> 1437.28, "2,20" -> 2.20, "30570" -> 30570."""
    s = text.strip().replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return Decimal(s)
    except InvalidOperation as exc:
        raise ValueError(f"not a number: {text!r}") from exc


def _date(text: str) -> date:
    return datetime.strptime(text, "%d.%m.%Y").date()


def decode(data: bytes) -> str:
    """The export is UTF-16 (with BOM); the HTML page itself is UTF-8."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    return data.decode("utf-8", errors="replace")


def keep_product(product: str) -> bool:
    return product.startswith(PRODUCT_PREFIXES) and not product.startswith(EXCLUDED_PRODUCTS)


def parse_bulletin(data: bytes, *, all_products: bool = False) -> Bulletin:
    """Parses one exported bulletin. Raises SourceError if the layout is not recognised."""
    text = decode(data)
    banner = _BANNER.search(html.unescape(_TAG.sub(" ", text)))
    if banner is None:
        raise SourceError("hal.gov.tr bulletin: date banner not found (layout changed?)")
    rows: list[HalgovRow] = []
    for row_html in _ROW.findall(text):
        cells = [html.unescape(_TAG.sub("", c)).strip() for c in _CELL.findall(row_html)]
        cells = [c for c in cells if c != ""]
        if len(cells) != 6 or cells[0] == "Ürün Adı":
            continue  # banner, header or spacer row
        product, variety, kind_label, price, volume, unit = cells
        if not all_products and not keep_product(product):
            continue
        rows.append(
            HalgovRow(
                product=product,
                variety=variety,
                kind=KINDS.get(kind_label, "unknown"),
                avg_price=parse_tr_number(price),
                volume=parse_tr_number(volume),
                unit=unit,
            )
        )
    return Bulletin(bulletin_date=_date(banner.group(1)), trade_date=_date(banner.group(2)), rows=rows)


# ---------------------------------------------------------------------------- fetching

_HIDDEN = re.compile(r"<input[^>]*type=\"hidden\"[^>]*>", re.I)
_NAME = re.compile(r'name="([^"]+)"')
_VALUE = re.compile(r'value="([^"]*)"')
_DATE_FIELD = re.compile(r'name="([^"]*\$)dateControl\$dateControlDate"')


def hidden_fields(page: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for tag in _HIDDEN.findall(page):
        name = _NAME.search(tag)
        if name:
            value = _VALUE.search(tag)
            fields[name.group(1)] = html.unescape(value.group(1)) if value else ""
    return fields


def form_prefix(page: str) -> str:
    """The web part's control prefix (e.g. `ctl00$ctl37$g_<guid>$`), found via the date field."""
    m = _DATE_FIELD.search(page)
    if m is None:
        raise SourceError("hal.gov.tr: date field not found on the form (layout changed?)")
    return m.group(1)


class HalgovFetcher:
    """Keeps the ASP.NET form state between dates: per bulletin one "Fiyat Bul" and one export."""

    def __init__(self, client: PoliteClient) -> None:
        self.client = client
        self._state: dict[str, str] | None = None
        self._prefix = ""

    def _start(self) -> None:
        page = self.client.get(URL).text
        self._prefix = form_prefix(page)
        self._state = hidden_fields(page)

    def bulletin(self, bulletin_date: date) -> bytes:
        """The exported bulletin for `bulletin_date` (its trades are from the day before)."""
        if self._state is None:
            self._start()
        assert self._state is not None
        shown = f"{bulletin_date.day}.{bulletin_date.month:02d}.{bulletin_date.year}"  # as the form shows it
        form = {**self._state, f"{self._prefix}dateControl$dateControlDate": shown}
        page = self.client.post(URL, data={**form, f"{self._prefix}btnGet": "Fiyat Bul"}).text
        banner = _BANNER.search(page)
        if banner is None or _date(banner.group(1)) != bulletin_date:
            self._state = None  # start over next time
            got = banner.group(1) if banner else "none"
            raise SourceError(f"hal.gov.tr: asked for {bulletin_date}, the page shows bulletin {got}")
        self._state = hidden_fields(page)
        export = {
            **self._state,
            f"{self._prefix}dateControl$dateControlDate": shown,
            f"{self._prefix}rblExcelOptions": "2",  # all pages
            f"{self._prefix}btnExcel": "Excel'e Çıkar",
        }
        response = self.client.post(URL, data=export)
        if "excel" not in response.headers.get("Content-Type", "").lower():
            raise SourceError(f"hal.gov.tr: export for {bulletin_date} did not return a spreadsheet")
        return response.content


def file_name(bulletin_date: date) -> str:
    return f"{bulletin_date.isoformat()}.xls"
