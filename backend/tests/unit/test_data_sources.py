"""Offline tests of the real-data parsers, the polite HTTP client and the fetchers (synthetic
fixtures; nothing touches the network)."""

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import requests

from citrus.data import fetch
from citrus.data.http import PoliteClient, SourceError
from citrus.data.sources import antalya, halgov, openmeteo, tcmb
from citrus.data.store import RawStore
from tests.data_fixtures import (
    ANTALYA_TEXT,
    FakeResponse,
    FakeSession,
    halgov_bulletin,
    halgov_form_page,
    openmeteo_hourly_json,
    openmeteo_json,
    tcmb_page,
)


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds

    def __call__(self) -> float:
        return self.now


def client_for(handler: Any, delay: float = 1.0) -> tuple[PoliteClient, FakeSession, Clock]:
    session = FakeSession(handler)
    clock = Clock()
    return (
        PoliteClient(session=session, delay=delay, timeout=5, sleep=clock.sleep, clock=clock),
        session,
        clock,
    )


# ---------------------------------------------------------------------------- hal.gov.tr


def test_parse_tr_number() -> None:
    assert halgov.parse_tr_number("1.437,28") == Decimal("1437.28")
    assert halgov.parse_tr_number("2,20") == Decimal("2.20")
    assert halgov.parse_tr_number("30570") == Decimal(30570)
    with pytest.raises(ValueError):
        halgov.parse_tr_number("abc")


def test_parse_bulletin_keeps_citrus_and_reads_dates() -> None:
    b = halgov.parse_bulletin(halgov_bulletin(date(2020, 1, 15)))
    assert (b.bulletin_date, b.trade_date) == (date(2020, 1, 15), date(2020, 1, 14))
    products = {r.product for r in b.rows}
    assert products == {"LİMON", "MANDALİNA SATSUMA", "NAR", "PORTAKAL"}  # no pears, no lemongrass
    finike = [r for r in b.rows if r.variety == "FİNİKE"]
    assert [(r.kind, r.avg_price, r.volume) for r in finike] == [
        ("conventional", Decimal("1437.28"), Decimal(452361)),
        ("good_practice", Decimal("2.41"), Decimal(20812)),
    ]
    assert any(r.variety == "ÇAVDIR" for r in b.rows)  # HTML entity decoded
    assert next(r for r in b.rows if r.product == "NAR").kind == "organic"


def test_parse_bulletin_all_products_and_empty_table() -> None:
    assert len(halgov.parse_bulletin(halgov_bulletin(date(2020, 1, 15)), all_products=True).rows) == 8
    empty = halgov.parse_bulletin(halgov_bulletin(date(2014, 1, 15), rows=[]))
    assert empty.rows == [] and empty.trade_date == date(2014, 1, 14)


def test_parse_bulletin_rejects_unknown_layout() -> None:
    with pytest.raises(SourceError):
        halgov.parse_bulletin("<table><tr><td>x</td></tr></table>".encode("utf-16"))


def halgov_handler(available: dict[date, bytes], *, wrong_banner: bool = False) -> Any:
    def handle(method: str, url: str, kwargs: dict[str, Any]) -> FakeResponse:
        if method == "GET":
            return FakeResponse(halgov_form_page())
        form = kwargs["data"]
        shown = form["ctl00$ctl37$g_abc$dateControl$dateControlDate"]
        d, m, y = (int(x) for x in shown.split("."))
        day = date(y, m, d)
        if "ctl00$ctl37$g_abc$btnGet" in form:
            return FakeResponse(halgov_form_page(date(2026, 11, 6) if wrong_banner else day))
        assert form["ctl00$ctl37$g_abc$rblExcelOptions"] == "2"
        assert form["__VIEWSTATE"] == f"state-{day.isoformat()}"  # state from the "Fiyat Bul" answer
        return FakeResponse(available[day], headers={"Content-Type": "application/ms-excel; charset=utf-16"})

    return handle


def test_halgov_fetcher_runs_the_form_flow_per_day(tmp_path: Path) -> None:
    days = [date(2024, 1, 2), date(2024, 1, 3)]
    client, session, clock = client_for(halgov_handler({d: halgov_bulletin(d) for d in days}))
    store = RawStore(tmp_path)
    r = fetch.fetch_halgov(
        store, client, date(2024, 1, 1), date(2024, 1, 2), today=date(2026, 11, 6), log=lambda _: None
    )
    assert (r.saved, r.skipped, r.failed) == (2, 0, [])
    assert [c[0] for c in session.calls] == ["GET", "POST", "POST", "POST", "POST"]
    assert session.calls[1][2]["data"]["ctl00$ctl37$g_abc$dateControl$dateControlDate"] == "2.01.2024"
    assert store.has("halgov", "2024-01-02.xls") and store.has("halgov", "2024-01-03.xls")
    assert len(clock.slept) == 4 and all(s == pytest.approx(1.0) for s in clock.slept)  # polite delay
    # A second run fetches nothing.
    again = fetch.fetch_halgov(
        store, client, date(2024, 1, 1), date(2024, 1, 2), today=date(2026, 11, 6), log=lambda _: None
    )
    assert (again.saved, again.skipped) == (0, 2)
    assert len(session.calls) == 5


def test_halgov_fetcher_rejects_a_banner_for_another_day(tmp_path: Path) -> None:
    client, _, _ = client_for(halgov_handler({}, wrong_banner=True))
    with pytest.raises(SourceError, match="failures in a row"):
        fetch.fetch_halgov(
            RawStore(tmp_path),
            client,
            date(2024, 1, 1),
            date(2024, 1, 10),
            today=date(2026, 11, 6),
            log=lambda _: None,
        )
    assert not RawStore(tmp_path).files("halgov")


def test_halgov_export_for_another_day_is_not_cached_and_a_rerun_fetches_it(tmp_path: Path) -> None:
    good, bad = date(2024, 1, 2), date(2024, 1, 3)
    # The form shows the right banner for both days, but the export of the second holds another bulletin.
    available = {good: halgov_bulletin(good), bad: halgov_bulletin(good)}
    client, _, _ = client_for(halgov_handler(available))
    store = RawStore(tmp_path)
    run = lambda: fetch.fetch_halgov(  # noqa: E731
        store, client, date(2024, 1, 1), date(2024, 1, 2), today=date(2026, 11, 6), log=lambda _: None
    )
    r = run()
    assert (r.saved, r.skipped, r.missing) == (1, 0, 0)
    assert len(r.failed) == 1 and r.failed[0].startswith("2024-01-03:") and "2024-01-02" in r.failed[0]
    assert store.has("halgov", "2024-01-02.xls") and not store.has("halgov", "2024-01-03.xls")
    # Once the site answers correctly, a plain rerun repairs the day.
    available[bad] = halgov_bulletin(bad)
    again = run()
    assert (again.saved, again.skipped, again.failed) == (1, 1, [])
    assert halgov.parse_bulletin(store.load("halgov", "2024-01-03.xls") or b"").bulletin_date == bad


def test_halgov_bulletin_without_citrus_is_saved_not_failed(tmp_path: Path) -> None:
    day = date(2024, 1, 2)
    client, _, _ = client_for(halgov_handler({day: halgov_bulletin(day, rows=[])}))
    store = RawStore(tmp_path)
    r = fetch.fetch_halgov(store, client, date(2024, 1, 1), date(2024, 1, 1), today=date(2026, 11, 6))
    assert (r.saved, r.failed) == (1, [])
    assert store.has("halgov", "2024-01-02.xls")


def _data_fetch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, handler: Any, *args: str) -> Any:
    from types import SimpleNamespace

    from typer.testing import CliRunner

    from citrus import cli
    from citrus.data import http

    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(http, "make_client", lambda _settings: client_for(handler)[0])
    return CliRunner().invoke(cli.app, ["data", "fetch", *args])


def test_data_fetch_exits_non_zero_when_a_file_failed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    good, bad = date(2024, 1, 2), date(2024, 1, 3)
    available = {good: halgov_bulletin(good), bad: halgov_bulletin(good)}
    args = ("halgov", "--from", "2024-01-01", "--to", "2024-01-02")
    result = _data_fetch(monkeypatch, tmp_path, halgov_handler(available), *args)
    assert result.exit_code == 1
    assert "1 saved, 0 already cached, 0 without data, 1 failed" in result.output
    assert "1 failed (not cached, run again to retry)" in result.output
    assert "halgov 2024-01-03:" in result.output
    # The rerun fetches only the failed day and succeeds.
    available[bad] = halgov_bulletin(bad)
    result = _data_fetch(monkeypatch, tmp_path, halgov_handler(available), *args)
    assert result.exit_code == 0, result.output
    assert "halgov: 1 saved, 1 already cached, 0 without data" in result.output


def test_data_fetch_days_without_a_bulletin_are_not_failures(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def handle(method: str, url: str, kwargs: dict[str, Any]) -> FakeResponse:
        return FakeResponse('{"d":{"Mesaj":"Fiyat listesi bulunamadı."}}')  # no PDF for these days

    args = ("antalya", "--from", "2026-11-01", "--to", "2026-11-02")
    result = _data_fetch(monkeypatch, tmp_path, handle, *args)
    assert result.exit_code == 0, result.output
    assert "antalya: 0 saved, 0 already cached, 2 without data" in result.output


# ---------------------------------------------------------------------------- Antalya


def test_antalya_parse_text() -> None:
    rows = {r.product: r for r in antalya.parse_text(ANTALYA_TEXT)}
    assert set(rows) == {"GREYFURT", "LİMON", "MANDALİNA", "NAR", "PORTAKAL SIKMALIK", "PORTAKAL"}
    assert (rows["LİMON"].low, rows["LİMON"].high) == (Decimal(12), Decimal(30))
    assert rows["PORTAKAL"].low == Decimal("30.00")  # "30.00" with a decimal point
    everything = {r.product: r for r in antalya.parse_text(ANTALYA_TEXT, all_products=True)}
    assert everything["Ahududu"].high == Decimal(2400)  # "2.400,00"
    assert everything["Dereotu"].unit == "Bağ"
    assert everything["LİME LİMON"].low == Decimal(160)
    assert "Ayva" in everything


def test_antalya_parse_price_variants() -> None:
    assert antalya.parse_price("30.00") == Decimal("30.00")
    assert antalya.parse_price("1.200,00") == Decimal("1200.00")
    assert antalya.parse_price("1.200") == Decimal(1200)


def test_antalya_names_match_with_or_without_turkish_letters() -> None:
    assert antalya.canonical_name("Portakal (Sıkmalık)") == "PORTAKAL SIKMALIK"
    assert antalya.canonical_name("Portakal  (S�kmal�k)") == "PORTAKAL SIKMALIK"
    assert antalya.canonical_name("Elma (Golden)") == "Elma (Golden)"


def test_antalya_fetch_saves_pdf_or_marks_missing(tmp_path: Path) -> None:
    def handle(method: str, url: str, kwargs: dict[str, Any]) -> FakeResponse:
        if method == "POST":
            if kwargs["json"]["tarih"] == "2026-11-02":
                return FakeResponse('{"d":{"PdfUrl":"/Hal/Uploads/x_02.11.2026.pdf","PdfDate":"02.11.2026"}}')
            return FakeResponse('{"d":{"Mesaj":"Fiyat listesi bulunamadı."}}')
        assert url == "https://gezipanel.antalya.bel.tr/Hal/Uploads/x_02.11.2026.pdf"
        return FakeResponse(b"%PDF-1.7 fake")

    client, session, _ = client_for(handle)
    store = RawStore(tmp_path)
    r = fetch.fetch_antalya(
        store, client, date(2026, 11, 1), date(2026, 11, 2), today=date(2026, 11, 20), log=lambda _: None
    )
    assert (r.saved, r.missing) == (1, 1)
    assert store.missing("antalya") == {"2026-11-01.pdf": store.missing("antalya")["2026-11-01.pdf"]}
    calls = len(session.calls)
    # Old missing days are not asked again.
    again = fetch.fetch_antalya(
        store, client, date(2026, 11, 1), date(2026, 11, 2), today=date(2026, 11, 20), log=lambda _: None
    )
    assert (again.saved, again.skipped, again.missing) == (0, 1, 1)
    assert len(session.calls) == calls


# ---------------------------------------------------------------------------- weather, CPI


def test_openmeteo_parse_daily() -> None:
    rows = openmeteo.parse_daily(openmeteo_json(date(2022, 1, 20), [14.5, None], [-0.5, 2.0]))
    assert rows[0].day == date(2022, 1, 20)
    assert (rows[0].tmax, rows[0].tmin) == (Decimal("14.50"), Decimal("-0.50"))
    assert rows[1].tmax is None
    with pytest.raises(SourceError):
        openmeteo.parse_daily(b'{"error": true}')


def test_openmeteo_parse_hourly_is_utc() -> None:
    rows = openmeteo.parse_hourly(openmeteo_hourly_json(datetime(2022, 1, 20, 2), [-1.25, None], [0.3, 0.0]))
    assert rows[0].ts == datetime(2022, 1, 20, 2)
    assert (rows[0].temperature, rows[0].precipitation) == (Decimal("-1.25"), Decimal("0.30"))
    assert rows[1].temperature is None
    local = json.loads(openmeteo_hourly_json(datetime(2022, 1, 20), [1.0]))
    local["utc_offset_seconds"] = 10800
    with pytest.raises(SourceError, match="UTC"):
        openmeteo.parse_hourly(json.dumps(local).encode())


def test_tcmb_chain_index_and_drift() -> None:
    page = tcmb_page(
        [("03-2025", "40.00", "2.00"), ("02-2025", "39.00", "1.00"), ("01-2025", "38.00", "10.00")]
    )
    changes = tcmb.parse_changes(page)
    assert [c.month for c in changes] == [date(2025, 1, 1), date(2025, 2, 1), date(2025, 3, 1)]
    index = tcmb.chain_index(changes)
    assert index[date(2025, 1, 1)] == Decimal(100)
    assert index[date(2025, 2, 1)] == Decimal("101.0000")
    assert index[date(2025, 3, 1)] == Decimal("103.0200")
    gap = tcmb.parse_changes(tcmb_page([("03-2025", "1", "1"), ("01-2025", "1", "1")]))
    with pytest.raises(SourceError, match="gap"):
        tcmb.chain_index(gap)


def test_tcmb_annual_drift_flags_inconsistent_annual_change() -> None:
    rows = [(f"{m:02d}-2024", "0", "1.00") for m in range(1, 13)] + [("01-2025", "12.68", "1.00")]
    changes = tcmb.parse_changes(tcmb_page(rows))
    index = tcmb.chain_index(changes)
    assert tcmb.annual_drift(changes, index) == []  # 1.01**12 - 1 = 12.68 %
    bad = [*rows[:-1], ("01-2025", "20.00", "1.00")]
    changes = tcmb.parse_changes(tcmb_page(bad))
    assert [m for m, _ in tcmb.annual_drift(changes, tcmb.chain_index(changes))] == [date(2025, 1, 1)]


# ---------------------------------------------------------------------------- HTTP client


def test_polite_client_retries_server_errors_then_gives_up() -> None:
    answers = [FakeResponse(status=503), FakeResponse("ok")]
    client, _, clock = client_for(lambda *_: answers.pop(0))
    assert client.get("https://example.test").text == "ok"
    assert clock.slept[0] == pytest.approx(2.0)  # backoff after the 503
    client, _, _ = client_for(lambda *_: FakeResponse(status=500))
    with pytest.raises(SourceError, match="gave up"):
        client.get("https://example.test")


def test_polite_client_retries_network_errors_and_fails_fast_on_4xx() -> None:
    def flaky(*_: Any) -> FakeResponse:
        raise requests.ConnectionError("down")

    client, _, _ = client_for(flaky)
    with pytest.raises(SourceError, match="gave up"):
        client.get("https://example.test")
    client, session, _ = client_for(lambda *_: FakeResponse(status=404))
    with pytest.raises(SourceError, match="404"):
        client.get("https://example.test")
    assert len(session.calls) == 1


def test_raw_store_compresses_transparently(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    store.write("halgov", "2024-01-02.xls", b"x" * 1000, compress=True)
    assert store.has("halgov", "2024-01-02.xls")
    [stored] = store.files("halgov", "*.xls")
    assert stored.name == "2024-01-02.xls.gz" and stored.stat().st_size < 100
    assert RawStore.logical_name(stored) == "2024-01-02.xls"
    assert RawStore.read(stored) == b"x" * 1000


# ---------------------------------------------------------------------------- ECB and USDA PSD (M6.1)


def _zip(name: str, text: str) -> bytes:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, text)
    return buf.getvalue()


def test_ecb_rates_derive_usd_try_and_skip_empty_days() -> None:
    from citrus.data.sources import ecb

    text = (
        "Date,USD,JPY,TRY,\n"
        "2024-01-03,1.0919,155.1,32.6,\n"
        "2024-01-02,1.0956,155.6,N/A,\n"
        "2024-01-01,N/A,N/A,N/A,\n"
    )
    rows = ecb.parse_zip(_zip("eurofxref-hist.csv", text))
    assert [r.day for r in rows] == [date(2024, 1, 2), date(2024, 1, 3)]
    assert rows[0].usd_try is None
    assert rows[1].usd_try == (Decimal("32.6") / Decimal("1.0919")).quantize(Decimal("0.000001"))


def test_ecb_rejects_a_file_without_try() -> None:
    from citrus.data.http import SourceError
    from citrus.data.sources import ecb

    with pytest.raises(SourceError):
        ecb.parse_zip(_zip("x.csv", "Date,USD\n2024-01-02,1.1\n"))
    with pytest.raises(SourceError):
        ecb.parse_zip(b"not a zip")


def test_usda_psd_keeps_turkish_citrus_supply_rows() -> None:
    from citrus.data.sources import usda_psd

    head = (
        "Commodity_Code,Commodity_Description,Country_Code,Country_Name,Market_Year,Calendar_Year,Month,"
        "Attribute_ID,Attribute_Description,Unit_ID,Unit_Description,Value\n"
    )
    rows = [
        '0571120,"Oranges, Fresh",TU,"Turkey",2024,2026,01,028,"Production",08,"(1000 MT)",1610.0000',
        '0571120,"Oranges, Fresh",TU,"Turkey",2024,2026,01,088,"Exports",08,"(1000 MT)",140.0000',
        '0571120,"Oranges, Fresh",TU,"Turkey",2024,2026,01,057,"Imports",08,"(1000 MT)",1.0000',
        '0571120,"Oranges, Fresh",ES,"Spain",2024,2026,01,028,"Production",08,"(1000 MT)",3000.0000',
        '0574000,"Apples, Fresh",TU,"Turkey",2024,2026,01,028,"Production",08,"(1000 MT)",4000.0000',
        '0572220,"Grapefruit, Fresh",TU,"Turkey",1977,1978,00,028,"Production",08,"(1000 MT)",12.0000',
    ]
    parsed = usda_psd.parse_zip(_zip("psd_fruits_vegetables.csv", head + "\n".join(rows) + "\n"))
    assert [(r.commodity, r.market_year, r.attribute, r.value_kt, r.revised) for r in parsed] == [
        ("grapefruit", 1977, "production", Decimal("12.0000"), date(1978, 1, 1)),
        ("oranges", 2024, "exports", Decimal("140.0000"), date(2026, 1, 1)),
        ("oranges", 2024, "production", Decimal("1610.0000"), date(2026, 1, 1)),
    ]
