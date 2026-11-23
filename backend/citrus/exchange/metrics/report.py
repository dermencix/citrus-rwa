"""Market quality report (M7.6.3): a Markdown table per product (Turkish) and the full JSON."""

from typing import Any

from citrus.exchange.metrics.measures import Quality, by_lot, by_product
from citrus.exchange.metrics.tape import Product, Tape

UNITS = {"round": "tur", "second": "sn", "event": "olay"}


def _num(v: float | None, fmt: str = ".1f", suffix: str = "") -> str:
    return "—" if v is None else f"{v:{fmt}}{suffix}"


def _pct(v: float | None) -> str:
    return "—" if v is None else f"%{v * 100:.0f}"


def measure(tape: Tape, **kwargs: Any) -> dict[str, Any]:
    """Products (main table) and lots (detail), as JSON-ready dicts."""
    products = by_product(tape, **kwargs)
    lots = by_lot(tape, **kwargs)
    return {
        "unit": tape.unit,
        "window": [tape.start_t, tape.end_t],
        "participant": kwargs.get("participant"),  # the market maker measured, if any
        "orders": {"placed": tape.placed, "cancelled": tape.cancelled, "rejected": tape.rejected},
        "products": [{"crop_id": p[0], "grade": p[1], **q.to_json()} for p, q in sorted(products.items())],
        "lots": [{"lot_id": lot, **q.to_json()} for lot, q in sorted(lots.items())],
    }


def markdown(
    tape: Tape,
    products: dict[Product, Quality],
    *,
    size_kg: int = 50,
    band_bps: int = 200,
    horizon: str | None = None,
    names: dict[Product, str] | None = None,
) -> str:
    unit = UNITS.get(tape.unit, tape.unit)
    header = [
        "Ürün",
        f"Gözlenen ({unit})",
        "İki taraflı",
        "Spread medyan / p90 (bps)",
        f"±%{band_bps / 100:g} derinlik alış / satış (kg)",
        f"{size_kg} kg gidiş-dönüş (bps) · doldurulabilir",
        "Etkin spread (bps)",
        f"Gerçekleşen / etki{f' @{horizon}' if horizon else ''} (bps)",
        "Kayma, mid'e (bps)",
        "İşlem · kg",
        f"Uzlaşma p50 / p95 ({unit})",
        "Bozulan",
    ]
    # §19: the market maker's RTS 8 style obligation, measured (only when a participant is given).
    with_mm = any(q.participant_obligation is not None for q in products.values())
    if with_mm:
        header += ["MM varlığı · uyumu (≥ 10 kg)"]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for p, q in sorted(products.items()):
        name = (names or {}).get(p, f"ürün {p[0]} · kalite {p[1]}")
        depth = q.depth_band_kg.get(str(band_bps), {})
        cost = q.cost_bps.get(str(size_kg), {})
        rs = q.realized.get(horizon, {}) if horizon else {}
        lat = q.latency.get("match_to_settled", {})
        cells = [
            name,
            _num(q.observed, ".0f"),
            _pct(q.two_sided_share),
            f"{_num(q.spread_bps.get('median'))} / {_num(q.spread_bps.get('p90'))}",
            f"{_num(depth.get('bid'))} / {_num(depth.get('ask'))}",
            f"{_num(cost.get('round_trip'))} · {_pct(cost.get('fillable_share'))}",
            _num(q.effective_spread_bps),
            f"{_num(rs.get('realized_bps'))} / {_num(rs.get('impact_bps'))}",
            _num(q.slippage_bps.get("vs_mid")),
            f"{q.trades} · {q.volume_kg:.1f}",
            f"{_num(lat.get('p50'), '.2f')} / {_num(lat.get('p95'), '.2f')}",
            _pct(q.busted_share),
        ]
        if with_mm:
            cells.append(f"{_pct(q.participant_presence)} · {_pct(q.participant_obligation)}")
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"
