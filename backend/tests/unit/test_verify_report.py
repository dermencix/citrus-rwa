"""verify's report form, without a chain: JSON-safe values, counts and the text layout."""

import json
from decimal import Decimal

from citrus.indexer.verify import Difference, LastEvent, Record, VerifyReport, format_text

WEI = 12 * 10**18


def _report() -> VerifyReport:
    report = VerifyReport(
        chain_id=31337, status="differences", deployment_id="31337:0xab", block=9, block_hash="0xcd"
    )
    report.groups["balance"].checked = 4
    report.groups["balance"].differences = 1
    report.groups["capacity"].checked = 2
    report.differences.append(
        Difference(
            "balance",
            "SIM balance 0x01",
            {"balance": (Decimal(WEI), WEI + 1)},
            Record("sim_balances", {"account": "0x01"}, "/accounts/0x01/portfolio"),
            LastEvent(8, 2, "0xtx", "MockSIM", "Transfer"),
        )
    )
    return report


def test_json_keeps_wei_exact_and_counts() -> None:
    data = json.loads(json.dumps(_report().to_json()))
    assert (data["checked"], data["differences_count"]) == (6, 1)
    assert data["groups"]["balance"] == {"checked": 4, "differences": 1}
    diff = data["differences"][0]
    assert diff["fields"]["balance"] == {"db": str(WEI), "chain": str(WEI + 1)}  # beyond 2^53: strings
    assert diff["record"] == {
        "table": "sim_balances",
        "key": {"account": "0x01"},
        "api": "/accounts/0x01/portfolio",
    }
    assert diff["last_event"] == {
        "block_number": 8,
        "log_index": 2,
        "tx_hash": "0xtx",
        "contract": "MockSIM",
        "event": "Transfer",
    }


def test_text_lists_where_what_and_groups_with_checks() -> None:
    text = format_text(_report())
    assert text[0] == "chain 31337 | deployment 31337:0xab | block 9 (0xcd)"
    assert text[1] == f"[balance] SIM balance 0x01: balance db={WEI} chain={WEI + 1}"
    assert text[2] == "    row: sim_balances(account=0x01) | api /accounts/0x01/portfolio"
    assert text[3] == "    last event: block 8 log 2 MockSIM.Transfer tx 0xtx"
    assert [line.split()[:2] for line in text[4:-1]] == [["DIFF", "balance"], ["ok", "capacity"]]
    assert text[-1] == "6 checks, 1 difference(s)"


def test_not_comparable_has_no_counts() -> None:
    report = VerifyReport(
        chain_id=1, status="not_comparable", reason="indexer has not ingested any block yet"
    )
    assert report.lines() == ["indexer has not ingested any block yet"]
    assert format_text(report) == ["chain 1", "not comparable: indexer has not ingested any block yet"]
