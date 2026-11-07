"""ECB euro foreign exchange reference rates, full history (daily since 1999; TRY since 2005):
https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip — one zip with one CSV, free to reuse
with attribution ("Source: ECB"). USD/TRY is derived as EUR/TRY ÷ EUR/USD.
"""

import csv
import io
import zipfile
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from citrus.data.http import PoliteClient, SourceError

SOURCE = "ecb"
URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"
FILE_NAME = "eurofxref-hist.zip"
ATTRIBUTION = "Döviz kurları: Avrupa Merkez Bankası (ECB) referans kurları"


@dataclass(frozen=True, slots=True)
class FxRow:
    day: date
    eur_usd: Decimal | None
    eur_try: Decimal | None

    @property
    def usd_try(self) -> Decimal | None:
        if self.eur_usd is None or self.eur_try is None or self.eur_usd <= 0:
            return None
        return (self.eur_try / self.eur_usd).quantize(Decimal("0.000001"))


def _num(v: str) -> Decimal | None:
    v = v.strip()
    if not v or v == "N/A":
        return None
    try:
        return Decimal(v)
    except InvalidOperation:
        return None


def parse_zip(data: bytes) -> list[FxRow]:
    """Rows with at least one of the two rates, oldest first."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            name = next(n for n in zf.namelist() if n.endswith(".csv"))
            text = zf.read(name).decode("utf-8")
    except (zipfile.BadZipFile, StopIteration, KeyError) as exc:
        raise SourceError("ECB: not a zip with a CSV inside") from exc
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None or not {"Date", "USD", "TRY"} <= set(reader.fieldnames):
        raise SourceError("ECB: CSV header without Date/USD/TRY")
    out: list[FxRow] = []
    for row in reader:
        try:
            day = date.fromisoformat(row["Date"].strip())
        except ValueError as exc:
            raise SourceError(f"ECB: bad date {row['Date']!r}") from exc
        usd, try_ = _num(row["USD"]), _num(row["TRY"])
        if usd is None and try_ is None:
            continue
        out.append(FxRow(day=day, eur_usd=usd, eur_try=try_))
    return sorted(out, key=lambda r: r.day)


def fetch(client: PoliteClient) -> bytes:
    response = client.get(URL)
    parse_zip(response.content)  # fail early on a bad answer
    return response.content
