"""CitrusPriceFeed (M5 mock oracle) and the Hal's link to it."""

from decimal import Decimal

from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, HalProduct, OracleConfig, PriceFeedLatest, PriceFeedReport
from citrus.indexer.handlers import find, get_or_create, on

C = "CitrusPriceFeed"


def _config(s: Session) -> OracleConfig:
    return get_or_create(s, OracleConfig, id=1)


@on(C, "PriceReported")
def price_reported(s: Session, e: ChainEvent) -> None:
    crop_id, grade = int(e.args["cropId"]), int(e.args["grade"])
    price, day, source_hash = Decimal(e.args["pricePerGram"]), int(e.args["day"]), e.args["sourceHash"]
    s.add(
        PriceFeedReport(
            block_number=e.block_number,
            log_index=e.log_index,
            crop_id=crop_id,
            grade=grade,
            day=day,
            price_per_gram=price,
            source_hash=source_hash,
            signer=e.args["signer"],
            admin_override=bool(e.args["adminOverride"]),
        )
    )
    admin = bool(e.args["adminOverride"])
    latest = get_or_create(
        s,
        PriceFeedLatest,
        {"price_per_gram": price, "day": day, "source_hash": source_hash, "admin_override": admin},
        crop_id=crop_id,
        grade=grade,
    )
    latest.price_per_gram, latest.day, latest.source_hash = price, day, source_hash
    latest.admin_override = admin


@on(C, "FeedConfigUpdated")
def feed_config(s: Session, e: ChainEvent) -> None:
    cfg = _config(s)
    cfg.heartbeat_days = int(e.args["heartbeatDays"])
    cfg.max_deviation_bps = int(e.args["maxDeviationBps"])


@on("HalBuyer", "PriceFeedSet")
def hal_feed_set(s: Session, e: ChainEvent) -> None:
    _config(s).hal_feed = e.args["feed"]


@on("HalBuyer", "ReferenceSynced")
def reference_synced(s: Session, e: ChainEvent) -> None:
    product = find(s, HalProduct, (int(e.args["cropId"]), int(e.args["grade"])))
    if product is None:  # the contract reverts for unconfigured products
        raise ValueError(f"ReferenceSynced for unknown product {e.args['cropId']}/{e.args['grade']}")
    product.ref_price_per_gram = Decimal(e.args["refPricePerGram"])
    product.ref_source_day = int(e.args["day"])
    product.ref_source_hash = e.args["sourceHash"]
    # The Hal copies the feed's latest report; its path is known if that is the indexed feed's latest
    # (same day and source hash). Otherwise (another feed contract) it stays unknown.
    latest = find(s, PriceFeedLatest, (product.crop_id, product.grade))
    same = (
        latest is not None
        and latest.day == product.ref_source_day
        and latest.source_hash == product.ref_source_hash
    )
    product.ref_admin_override = latest.admin_override if same and latest is not None else None
