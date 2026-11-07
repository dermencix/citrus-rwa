"""Synthetic stand-ins for the real data sources' raw files, in the same formats (ADR-0003: real
downloads never enter the repository). Values are made up."""

import json
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from typing import Any

# (product, variety, kind label, price, volume, unit), as the hal.gov.tr export prints them
HalgovCells = tuple[str, str, str, str, str, str]

DEFAULT_HALGOV_ROWS: list[HalgovCells] = [
    ("ARMUT", "SANTAMARİ", "Geleneksel(Konvansiyonel)", "42,02", "704744", "Kg"),
    ("LİMON", "LEMAS", "Geleneksel(Konvansiyonel)", "3,40", "1189025", "Kg"),
    ("LİMON OTU (LİMON GRASS)", "LİMON OTU(LİMON GRASS)", "İyi Tarım", "5,52", "154", "Kg"),
    ("MANDALİNA SATSUMA", "MANDALİNA SATSUMA", "Geleneksel(Konvansiyonel)", "2,15", "361511", "Kg"),
    ("NAR", "NAR", "Organik Tarım", "2,56", "3451", "Kg"),
    ("PORTAKAL", "&#199;AVDIR", "Geleneksel(Konvansiyonel)", "1,67", "32239", "Kg"),
    ("PORTAKAL", "FİNİKE", "Geleneksel(Konvansiyonel)", "1.437,28", "452361", "Kg"),
    ("PORTAKAL", "FİNİKE", "İyi Tarım", "2,41", "20812", "Kg"),
]


def halgov_bulletin(bulletin_date: date, rows: Sequence[HalgovCells] = DEFAULT_HALGOV_ROWS) -> bytes:
    """An "Excel'e Çıkar" export: UTF-16 HTML with a date banner, a header and padded cells."""
    trade = bulletin_date - timedelta(days=1)
    banner = (
        f"Bülten Tarihi : {bulletin_date.day}.{bulletin_date.month:02d}.{bulletin_date.year} "
        f"({trade.day}.{trade.month:02d}.{trade.year} Tarihli Veriler Kullanılmıştır.)"
    )
    body = [
        "<style> .textmode { mso-number-format:\\@; } </style><table>",
        f'\t<tr>\n\t\t<td style="text-align:center;font:bold;">{banner}</td>\n\t</tr>',
        "\t<tr><td>Ürün Adı</td><td>Ürün Cinsi</td><td>Ürün Türü</td><td>Ortalama Fiyat</td>"
        "<td>İşlem Hacmi</td><td>Birim Adı</td></tr>",
    ]
    for product, variety, kind, price, volume, unit in rows:
        body.append(
            f"\t<tr><td></td><td>{product}</td><td></td><td>{variety}</td><td></td><td>{kind}</td>"
            f"<td></td><td>{price}</td><td></td><td>{volume}</td><td></td><td>{unit}</td></tr>"
        )
    body.append("</table>")
    return "\n".join(body).encode("utf-16")


def halgov_form_page(bulletin_date: date | None = None, prefix: str = "ctl00$ctl37$g_abc$") -> str:
    """The FiyatDetaylari.aspx page: hidden ASP.NET state, the date field and (after "Fiyat Bul")
    the bulletin banner."""
    banner = ""
    if bulletin_date is not None:
        trade = bulletin_date - timedelta(days=1)
        banner = (
            f"<span>Bülten Tarihi : {bulletin_date.day}.{bulletin_date.month:02d}.{bulletin_date.year} "
            f"({trade.day}.{trade.month:02d}.{trade.year} Tarihli Veriler Kullanılmıştır.)</span>"
        )
    state = (bulletin_date or date(2000, 1, 1)).isoformat()
    return (
        '<form><input type="hidden" name="__VIEWSTATE" id="__VIEWSTATE" value="state-'
        + state
        + '" /><input type="hidden" name="__EVENTVALIDATION" value="ev&amp;1" />'
        + f'<input name="{prefix}dateControl$dateControlDate" type="text" value="6.11.2026" />'
        + banner
        + "</form>"
    )


ANTALYA_TEXT = (
    "                                       \n"
    "EN D���K EN Y�KSEK EN D���K EN Y�KSEK\n"
    "55 Ayva Kg 30.00 65.00\n"
    "1 Biber(Dolma) Kg 35,00 50,00 56 Armut (Santamariya) Kg 30,00 75,00\n"
    "6 Biber (Sivri) Kg 30,00 60,00 61 Greyfurt Kg 25,00 35,00\n"
    "9 Dereotu Ba� 5,00 12,00 66 Limon Kg 12,00 30,00\n"
    "12 67 Mandalina Kg 20,00 40,00\n"
    "13 Domates (Pembe) Kg 45,00 80,00 68 Nar Kg 15,00 50,00\n"
    "70 Portakal (S�kmal�k) Kg 20,00 40,00\n"
    "15 Fasulye Kg 50,00 90,00 73 Portakal (Meyvelik) Kg 30.00 50,00\n"
    "24 Karnabahar Kg 20,00 40,00 75 Ahududu Kg 1.200,00 2.400,00\n"
    "31 Marul (Aysberk) Adet 18,00 40,00 81 Lime Limon Kg 160,00 290,00\n"
)


def openmeteo_json(start: date, tmax: Iterable[float | None], tmin: Iterable[float | None]) -> bytes:
    tmax, tmin = list(tmax), list(tmin)
    days = [(start + timedelta(days=i)).isoformat() for i in range(len(tmax))]
    doc: dict[str, Any] = {
        "latitude": 36.379612,
        "longitude": 30.273794,
        "daily": {
            "time": days,
            "temperature_2m_max": tmax,
            "temperature_2m_min": tmin,
            "precipitation_sum": [0.0] * len(days),
            "et0_fao_evapotranspiration": [1.0] * len(days),
        },
    }
    return json.dumps(doc).encode()


def openmeteo_hourly_json(
    start: datetime, temperature: Iterable[float | None], precipitation: Iterable[float | None] | None = None
) -> bytes:
    """Hourly archive answer in UTC (`timezone=GMT`)."""
    temps = list(temperature)
    rain = list(precipitation) if precipitation is not None else [0.0] * len(temps)
    doc: dict[str, Any] = {
        "latitude": 36.379612,
        "longitude": 30.273794,
        "utc_offset_seconds": 0,
        "hourly": {
            "time": [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(len(temps))],
            "temperature_2m": temps,
            "precipitation": rain,
        },
    }
    return json.dumps(doc).encode()


def tcmb_page(rows: Sequence[tuple[str, str, str]]) -> bytes:
    """TCMB consumer prices table: (MM-YYYY, annual %, monthly %), newest first like the real page."""
    cells = "".join(f"<tr><td>{m}</td><td>{a}</td><td>{mo}</td></tr>" for m, a, mo in rows)
    return (
        "<html><table><tr><th>Ay-Yıl</th><th>TÜFE (Yıllık % Değişim)</th><th>TÜFE (Aylık % Değişim)</th></tr>"
        + cells
        + "</table></html>"
    ).encode()


class FakeResponse:
    def __init__(self, content: bytes | str = b"", status: int = 200, headers: dict[str, str] | None = None):
        self.content = content.encode() if isinstance(content, str) else content
        self.status_code = status
        self.headers = headers or {}

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.content)


class FakeSession:
    """Answers requests from a handler and records them."""

    def __init__(self, handler: Any) -> None:
        self.handler = handler
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append(("GET", url, kwargs))
        return self.handler("GET", url, kwargs)

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append(("POST", url, kwargs))
        return self.handler("POST", url, kwargs)
