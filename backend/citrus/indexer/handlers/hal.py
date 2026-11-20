from decimal import Decimal

from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, HalDailyFill, HalProduct, HalPurchase
from citrus.indexer.handlers import get_or_create, on
from citrus.indexer.handlers.harvest import require_lot

C = "HalBuyer"


@on(C, "ProductConfigured")
def product_configured(s: Session, e: ChainEvent) -> None:
    product = get_or_create(
        s,
        HalProduct,
        {"ref_price_per_gram": Decimal(0), "daily_limit_grams": 0, "slope_bps": 0},
        crop_id=int(e.args["cropId"]),
        grade=int(e.args["grade"]),
    )
    product.ref_price_per_gram = Decimal(e.args["refPricePerGram"])
    product.daily_limit_grams = int(e.args["dailyLimitGrams"])
    product.slope_bps = int(e.args["slopeBps"])
    product.ref_source_day = None  # set by hand, not from the feed
    product.ref_source_hash = None
    product.ref_admin_override = None


@on(C, "HalPurchase")
def purchase(s: Session, e: ChainEvent) -> None:
    lot_id, grams = int(e.args["lotId"]), int(e.args["grams"])
    crop_id, grade, day = int(e.args["cropId"]), int(e.args["grade"]), int(e.args["day"])
    s.add(
        HalPurchase(
            block_number=e.block_number,
            log_index=e.log_index,
            seller=e.args["seller"],
            lot_id=lot_id,
            crop_id=crop_id,
            grade=grade,
            day=day,
            grams=grams,
            total_price=Decimal(e.args["totalPrice"]),
        )
    )
    get_or_create(s, HalDailyFill, {"grams": 0}, day=day, crop_id=crop_id, grade=grade).grams += grams
    # The matching burn (TransferSingle to zero, same tx) counts it in burned_grams.
    require_lot(s, lot_id).consumed_grams += grams
