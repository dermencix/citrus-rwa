"""USDA Foreign Agricultural Service, Production, Supply and Distribution (PSD) database, fruits and
vegetables: https://apps.fas.usda.gov/psdonline/downloads/psd_fruits_vegetables_csv.zip — US
government work (public domain). Turkey's citrus rows give production and exports per marketing year
(October-September for Turkish citrus) in 1000 t.

Values are the latest revision, not the first estimate: the "Calendar_Year"/"Month" columns say when a
row was last revised. Using them as of an earlier date is an approximation (ADR-0004).
"""

import csv
import io
import zipfile
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from citrus.data.http import PoliteClient, SourceError

SOURCE = "usda_psd"
URL = "https://apps.fas.usda.gov/psdonline/downloads/psd_fruits_vegetables_csv.zip"
FILE_NAME = "psd_fruits_vegetables_csv.zip"
ATTRIBUTION = "Rekolte ve ihracat: USDA FAS, Production, Supply and Distribution (PSD) veritabanı"

COUNTRY = "TU"
COMMODITIES = {
    "Oranges, Fresh": "oranges",
    "Tangerines/Mandarins, Fresh": "mandarins",
    "Lemons/Limes, Fresh": "lemons",
    "Grapefruit, Fresh": "grapefruit",
}
ATTRIBUTES = {"Production": "production", "Exports": "exports", "Fresh Dom. Consumption": "domestic"}


@dataclass(frozen=True, slots=True)
class SupplyRow:
    commodity: str  # oranges | mandarins | lemons | grapefruit
    market_year: int  # 2025 = the 2025/26 season
    attribute: str  # production | exports | domestic
    value_kt: Decimal  # 1000 metric tons
    revised: date | None  # first day of the month of the last revision


def _revised(year: str, month: str) -> date | None:
    try:
        y, m = int(year), int(month)
    except ValueError:
        return None
    return date(y, m or 1, 1) if 1900 < y < 2200 and 0 <= m <= 12 else None


def parse_zip(data: bytes) -> list[SupplyRow]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            name = next(n for n in zf.namelist() if n.endswith(".csv"))
            text = zf.read(name).decode("utf-8-sig")
    except (zipfile.BadZipFile, StopIteration, KeyError) as exc:
        raise SourceError("USDA PSD: not a zip with a CSV inside") from exc
    reader = csv.DictReader(io.StringIO(text))
    need = {"Commodity_Description", "Country_Code", "Market_Year", "Attribute_Description", "Value"}
    if reader.fieldnames is None or not need <= set(reader.fieldnames):
        raise SourceError("USDA PSD: unexpected CSV header")
    out: list[SupplyRow] = []
    for row in reader:
        commodity = COMMODITIES.get(row["Commodity_Description"])
        attribute = ATTRIBUTES.get(row["Attribute_Description"])
        if row["Country_Code"] != COUNTRY or commodity is None or attribute is None:
            continue
        try:
            value = Decimal(row["Value"])
            year = int(row["Market_Year"])
        except (InvalidOperation, ValueError) as exc:
            raise SourceError(f"USDA PSD: bad row {row}") from exc
        out.append(
            SupplyRow(
                commodity=commodity,
                market_year=year,
                attribute=attribute,
                value_kt=value,
                revised=_revised(row.get("Calendar_Year", ""), row.get("Month", "")),
            )
        )
    return sorted(out, key=lambda r: (r.commodity, r.attribute, r.market_year))


def fetch(client: PoliteClient) -> bytes:
    response = client.get(URL)
    parse_zip(response.content)
    return response.content
