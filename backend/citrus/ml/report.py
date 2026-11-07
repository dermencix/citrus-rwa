"""Text outputs of an evaluation: the CLI summary table, model cards (.md) and the backtest CSV.

Everything here works on the stored JSON shape (`MetricRow` as dicts), so `citrus ml report` can
print an earlier evaluation without recomputing it.
"""

import csv
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from citrus.ml.evaluate import ALL_CROPS, PERIODS, RAW_SUFFIX, SELECTION_PERIOD, Forecast

FAMILY_LABELS = {
    "naive_last": "Naif: geçen hafta",
    "naive_seasonal": "Naif: mevsimsel değişim",
    "naive_last_year": "Naif: geçen yılın aynı haftası",
    "ridge": "Ridge regresyon",
    "catboost": "CatBoost (conformal aralık)",
    "catboost" + RAW_SUFFIX: "CatBoost (ham quantile aralığı)",
    "ridge_resid": "Ridge, mevsimsel naif üstüne artık",
    "catboost_resid": "CatBoost, mevsimsel naif üstüne artık (conformal)",
    "catboost_resid" + RAW_SUFFIX: "CatBoost artık (ham quantile aralığı)",
    "combo": "Kombinasyon: mevsimsel naif + Ridge + CatBoost ortalaması",
}
SUMMARY_PERIODS = ("validation", "test", "holdout")


def _pick(metrics: Iterable[Mapping[str, Any]], **where: Any) -> dict[str, Any] | None:
    for m in metrics:
        if all(m[k] == v for k, v in where.items()):
            return dict(m)
    return None


def _fmt(v: float | None, spec: str) -> str:
    return "-" if v is None else format(v, spec)


def _val(m: Mapping[str, Any] | None, key: str) -> float | None:
    return None if m is None else m[key]


def families(metrics: Iterable[Mapping[str, Any]], horizon: int) -> list[str]:
    seen = {m["family"] for m in metrics if m["horizon"] == horizon}
    return [f for f in FAMILY_LABELS if f in seen]


def summary_lines(metrics: Sequence[Mapping[str, Any]], selected: Mapping[str, str]) -> list[str]:
    """Per horizon and family: validation MAE, test MAE/MAPE/skill/coverage, holdout MAE."""
    head = (
        f"{'h':>2} {'family':<20} {'val MAE':>8} {'test MAE':>9} {'MAPE%':>6} "
        f"{'skill':>6} {'cov80':>6} {'cov90':>6} {'hold MAE':>9}"
    )
    lines = [head]
    horizons = sorted({int(m["horizon"]) for m in metrics})
    for h in horizons:
        for fam in families(metrics, h):
            val = _pick(metrics, family=fam, horizon=h, period="validation", crop=ALL_CROPS)
            test = _pick(metrics, family=fam, horizon=h, period="test", crop=ALL_CROPS)
            hold = _pick(metrics, family=fam, horizon=h, period="holdout", crop=ALL_CROPS)
            mark = "*" if selected.get(str(h)) == fam else " "
            lines.append(
                f"{h:>2} {fam + mark:<20} {_fmt(_val(val, 'mae'), '.2f'):>8} "
                f"{_fmt(_val(test, 'mae'), '.2f'):>9} {_fmt(_val(test, 'mape'), '.1f'):>6} "
                f"{_fmt(_val(test, 'skill'), '+.2f'):>6} {_fmt(_val(test, 'coverage80'), '.2f'):>6} "
                f"{_fmt(_val(test, 'coverage90'), '.2f'):>6} {_fmt(_val(hold, 'mae'), '.2f'):>9}"
            )
    lines.append(f"* selected on the {SELECTION_PERIOD} period (MAE); MAE in base-month TL/kg")
    return lines


def model_card(
    horizon: int,
    metrics: Sequence[Mapping[str, Any]],
    selected: Mapping[str, str],
    config: Mapping[str, Any],
    data_hash: str,
) -> str:
    sel = selected.get(str(horizon), "-")
    out = [
        f"# Model kartı: Hal fiyatı, {horizon} hafta sonrası",
        "",
        "Karar desteğidir, garanti değildir. Gerçek dünyada kullanılmak üzere doğrulanmamıştır.",
        "",
        f"- **Hedef:** `log(p[t+{horizon}] / p[t])`, ürün başına haftalık hacim ağırlıklı reel Hal fiyatı "
        "(hal.gov.tr, Ekim 2026 TL'si). Yalnızca mevsim içi haftalar.",
        f"- **Seçilen model:** {FAMILY_LABELS.get(sel, sel)} (`{SELECTION_PERIOD}` döneminin MAE'sine göre).",
        f"- **Veri:** `{data_hash}`; ürünler: {', '.join(config.get('crops', []))}.",
        f"- **Kesimler (yıllık genişleyen pencere):** {', '.join(config.get('cutoffs', []))}.",
        "- **Dönemler (origin yılı):** "
        + ", ".join(f"{k} {lo}–{hi}" for k, (lo, hi) in PERIODS.items())
        + ". Test ve son kontrol dönemlerine bakılarak ayar yapılmadı.",
        "- **Aralıklar:** split conformal, origin yılından önceki "
        f"{config.get('calibration_weeks')} haftanın geriye dönük tahminleriyle kalibre; CatBoost için CQR.",
        "",
        "## Havuz metrikleri",
        "",
        "| Model | Dönem | n | MAE (TL/kg) | MAPE % | Beceri | %80 kapsama | %90 kapsama "
        "| %80 genişlik | Pinball |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for fam in families(metrics, horizon):
        for period in SUMMARY_PERIODS:
            m = _pick(metrics, family=fam, horizon=horizon, period=period, crop=ALL_CROPS)
            if m is None:
                continue
            out.append(
                f"| {FAMILY_LABELS[fam]} | {period} | {m['n']} | {m['mae']:.2f} | {m['mape']:.1f} | "
                f"{_fmt(m['skill'], '+.2f')} | {m['coverage80']:.2f} | {m['coverage90']:.2f} | "
                f"{m['width80']:.1f} | {m['pinball']:.4f} |"
            )
    years = sorted({m["period"] for m in metrics if str(m["period"]).isdigit()})
    out += [
        "",
        f'## Yıl yıl: {FAMILY_LABELS.get(sel, sel)} ve naif "geçen hafta"',
        "",
        "| Yıl | n | MAE | MAPE % | Beceri | %80 kapsama | Naif MAE |",
        "|---|---|---|---|---|---|---|",
    ]
    for y in years:
        m = _pick(metrics, family=sel, horizon=horizon, period=y, crop=ALL_CROPS)
        b = _pick(metrics, family="naive_last", horizon=horizon, period=y, crop=ALL_CROPS)
        if m is None:
            continue
        out.append(
            f"| {y} | {m['n']} | {m['mae']:.2f} | {m['mape']:.1f} | {_fmt(m['skill'], '+.2f')} | "
            f"{m['coverage80']:.2f} | {_fmt(_val(b, 'mae'), '.2f')} |"
        )
    out += [
        "",
        "## Bilinen zayıflıklar",
        "",
        "- Ulusal ortalama fiyattır; Kumluca'daki yerel fiyat farklı olabilir.",
        "- Reel fiyat aynı ayın TÜFE'siyle deflate edilir; TÜFE ~1 ay sonra yayımlanır (küçük sızıntı).",
        "- 2025 bir kırılma yılıdır (don ve arz şoku); tek yılın sonucu genellenmemelidir.",
        "- Ürün başına ~490 hafta var; model altı ürünü tek havuzda öğrenir.",
        "",
    ]
    return "\n".join(out)


def write_outputs(
    out_dir: Path,
    metrics: Sequence[Mapping[str, Any]],
    selected: Mapping[str, str],
    config: Mapping[str, Any],
    data_hash: str,
    forecasts: Iterable[Forecast],
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for h in sorted({int(m["horizon"]) for m in metrics}):
        p = out_dir / f"model-card-h{h}.md"
        p.write_text(model_card(h, metrics, selected, config, data_hash), encoding="utf-8")
        written.append(p)
    p = out_dir / "backtest.csv"
    with p.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(
            [
                "crop",
                "origin_week",
                "horizon",
                "family",
                "cutoff",
                "origin_real",
                "q05",
                "q10",
                "q50",
                "q90",
                "q95",
                "actual",
            ]
        )
        for f in forecasts:
            w.writerow(
                [
                    f.crop,
                    f.origin.isoformat(),
                    f.horizon,
                    f.family,
                    f.cutoff.isoformat(),
                    f"{f.origin_price:.4f}",
                    *(f"{v:.6f}" for v in f.q),
                    "" if f.actual is None else f"{f.actual:.6f}",
                ]
            )
    written.append(p)
    return written


def ablation_lines(results: Sequence[tuple[str, Any]]) -> list[str]:
    """One row per (group set, family, horizon): validation / test / holdout MAE and test skill."""
    head = (
        f"{'groups':<34} {'family':<16} {'h':>2} {'val MAE':>8} {'test MAE':>9} {'skill':>6} "
        f"{'cov80':>6} {'hold MAE':>9}"
    )
    lines = [head]
    for label, ev in results:
        metrics = [asdict(m) for m in ev.metrics]
        for h in sorted({int(m["horizon"]) for m in metrics}):
            for fam in families(metrics, h):
                if fam.endswith(RAW_SUFFIX) or fam == "naive_last":
                    continue
                val = _pick(metrics, family=fam, horizon=h, period="validation", crop=ALL_CROPS)
                test = _pick(metrics, family=fam, horizon=h, period="test", crop=ALL_CROPS)
                hold = _pick(metrics, family=fam, horizon=h, period="holdout", crop=ALL_CROPS)
                lines.append(
                    f"{label:<34} {fam:<16} {h:>2} {_fmt(_val(val, 'mae'), '.3f'):>8} "
                    f"{_fmt(_val(test, 'mae'), '.3f'):>9} {_fmt(_val(test, 'skill'), '+.2f'):>6} "
                    f"{_fmt(_val(test, 'coverage80'), '.2f'):>6} {_fmt(_val(hold, 'mae'), '.3f'):>9}"
                )
    lines.append("MAE in base-month TL/kg; skill vs naive 'last week'. Choose on validation only.")
    return lines
