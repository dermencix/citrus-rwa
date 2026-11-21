"""The operator's reading of `FillFailed` reasons (M7.4): which order a failed fill blames."""

from eth_abi.abi import encode
from web3 import Web3

from citrus.exchange.order import BUY, SELL
from citrus.exchange.settler import RoundReport, culprit_of, decode_reason

MAKER = "0x" + "01" * 32
TAKER = "0x" + "02" * 32
BUYER = "0x" + "aa" * 20


def reason(signature: str, types: list[str], args: list[object]) -> str:
    return "0x" + (Web3.keccak(text=signature)[:4] + encode(types, args)).hex()


def test_errors_naming_an_order_blame_it() -> None:
    bad_sig = reason("InvalidSignature(bytes32)", ["bytes32"], [bytes.fromhex(MAKER[2:])])
    assert culprit_of(bad_sig, MAKER, TAKER, BUYER, SELL) == ("InvalidSignature", "maker")
    no_sim = reason("SimNotApproved(bytes32)", ["bytes32"], [bytes.fromhex(TAKER[2:])])
    assert culprit_of(no_sim, MAKER, TAKER, BUYER, SELL) == ("SimNotApproved", "taker")
    stale = reason(
        "StaleEpoch(bytes32,uint64,uint64)", ["bytes32", "uint64", "uint64"], [bytes.fromhex(TAKER[2:]), 0, 1]
    )
    assert culprit_of(stale, MAKER, TAKER, BUYER, BUY) == ("StaleEpoch", "taker")


def test_a_refusing_buyer_contract_blames_the_buyers_order() -> None:
    refused = reason("ERC1155InvalidReceiver(address)", ["address"], [BUYER])
    assert culprit_of(refused, MAKER, TAKER, BUYER, BUY) == ("ERC1155InvalidReceiver", "maker")
    assert culprit_of(refused, MAKER, TAKER, BUYER, SELL) == ("ERC1155InvalidReceiver", "taker")


def test_other_reasons_blame_neither() -> None:
    inactive = reason("LotNotActive(uint256,uint8)", ["uint256", "uint8"], [1, 2])
    assert culprit_of(inactive, MAKER, TAKER, BUYER, SELL) == ("LotNotActive", "none")
    assert culprit_of(reason("SameSide()", [], []), MAKER, TAKER, BUYER, SELL) == ("SameSide", "none")
    assert culprit_of("0x", MAKER, TAKER, BUYER, SELL) == (None, "none")
    assert culprit_of("0xdeadbeef", MAKER, TAKER, BUYER, SELL) == (None, "none")
    # A hash that is neither order's (an operator mistake) blames neither.
    other = reason("InvalidSignature(bytes32)", ["bytes32"], [b"\x09" * 32])
    assert culprit_of(other, MAKER, TAKER, BUYER, SELL) == ("InvalidSignature", "none")


def test_decode_reason_keeps_the_name_of_malformed_data() -> None:
    truncated = Web3.keccak(text="InvalidSignature(bytes32)")[:4].hex()
    assert decode_reason("0x" + truncated) == ("InvalidSignature", [])


def test_round_report_reads() -> None:
    assert str(RoundReport(commands=2, new_fills=1, batches=1, settled=1)) == (
        "2 command(s) to the engine, 1 new fill(s), 1 batch(es): 1 settled, 0 busted"
    )
