from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, SimClockState
from citrus.indexer.handlers import get_or_create, on


@on("SimClock", "DayAdvanced")
def day_advanced(s: Session, e: ChainEvent) -> None:
    get_or_create(s, SimClockState, id=1).today = int(e.args["newDay"])
