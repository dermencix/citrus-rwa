"""Antalya Büyükşehir Belediyesi — daily wholesale market (Toptancı Hali) bulletin.

https://www.antalya.bel.tr/tr/halden-gunluk-fiyatlar embeds a panel whose date picker calls
`Methods.aspx/GetGunlukHalFiyatPdf` and gets back a one-page PDF with the low and high price per
product. No variety, grade or volume. The archive only reaches back to about August 2026, so this
series is collected going forward and used as a regional check (ADR-0003), not in the simulation.
"""

import io
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from citrus.data.http import PoliteClient, SourceError
from citrus.data.sources.halgov import keep_product

SOURCE = "antalya"
PANEL = "https://gezipanel.antalya.bel.tr"
ENDPOINT = f"{PANEL}/Methods.aspx/GetGunlukHalFiyatPdf"
FIRST_DAY = date(2026, 8, 1)

# Depending on the PDF and the extractor, Turkish letters may come out right or as U+FFFD; names
# are compared in folded form and mapped to the hal.gov.tr product names used everywhere else.
_NAMES = {
    "Limon": "LİMON",
    "Mandalina": "MANDALİNA",
    "Nar": "NAR",
    "Portakal (Sıkmalık)": "PORTAKAL SIKMALIK",
    "Portakal (Meyvelik)": "PORTAKAL",
    "Greyfurt": "GREYFURT",
    "Lime Limon": "LİME LİMON",
}


def fold(name: str) -> str:
    """Comparable form: whitespace collapsed, every non-ASCII letter (or a lost one) becomes "?"."""
    return re.sub(r"[^\x20-\x7e]", "?", re.sub(r"\s+", " ", name).strip())


CANONICAL = {fold(k): v for k, v in _NAMES.items()}

_ENTRY = re.compile(
    r"(?<![\d,.])\d{1,3}\s+(?P<name>[^\d\n]+?)\s+(?P<unit>Kg|Adet|Ba\S)\s+(?P<lo>\d[\d.,]*)\s+(?P<hi>\d[\d.,]*)"
)


@dataclass(frozen=True, slots=True)
class AntalyaRow:
    product: str
    raw_name: str
    unit: str
    low: Decimal
    high: Decimal


def parse_price(text: str) -> Decimal:
    """The bulletin mixes "30.00", "35,00" and "1.200,00"."""
    s = text.strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") == 1 and len(s.split(".")[1]) == 2:
        pass  # decimal point
    else:
        s = s.replace(".", "")
    try:
        return Decimal(s)
    except InvalidOperation as exc:
        raise ValueError(f"not a price: {text!r}") from exc


def canonical_name(raw: str) -> str:
    """hal.gov.tr product name for known citrus rows; otherwise the raw name, cleaned."""
    cleaned = re.sub(r"\s+", " ", raw).strip()
    return CANONICAL.get(fold(cleaned), cleaned)


def parse_text(text: str, *, all_products: bool = False) -> list[AntalyaRow]:
    """Rows from the PDF text layer. Lines hold one or two "no name unit low high" entries."""
    rows: list[AntalyaRow] = []
    for line in text.splitlines():
        for m in _ENTRY.finditer(line):
            name = canonical_name(m.group("name"))
            if not all_products and not keep_product(name):
                continue
            unit = "Kg" if m.group("unit") == "Kg" else ("Adet" if m.group("unit") == "Adet" else "Bağ")
            rows.append(
                AntalyaRow(
                    product=name,
                    raw_name=m.group("name").strip(),
                    unit=unit,
                    low=parse_price(m.group("lo")),
                    high=parse_price(m.group("hi")),
                )
            )
    return rows


def pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    if not data.startswith(b"%PDF"):
        raise SourceError("Antalya bulletin: not a PDF")
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)


def fetch_pdf(client: PoliteClient, day: date) -> bytes | None:
    """The bulletin PDF for `day`, or None if the municipality has none (Sundays, holidays, gaps)."""
    response = client.post(ENDPOINT, json={"tarih": day.isoformat()})
    try:
        result = response.json().get("d") or {}
    except ValueError as exc:
        raise SourceError(f"Antalya panel: unexpected answer for {day}") from exc
    url = result.get("PdfUrl")
    if not url:
        return None
    pdf = client.get(PANEL + url if url.startswith("/") else url)
    if not pdf.content.startswith(b"%PDF"):
        raise SourceError(f"Antalya panel: {url} is not a PDF")
    return pdf.content


def file_name(day: date) -> str:
    return f"{day.isoformat()}.pdf"
