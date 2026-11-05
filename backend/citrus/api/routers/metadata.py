"""NFT metadata (design doc §7.5): versioned static traits from the database, plus links to the API
for data that changes (owner, seasons, farm operations)."""

from typing import Any

from fastapi import APIRouter, HTTPException, status

from citrus.api.deps import Db, SettingsDep, today
from citrus.api.views import tree_label
from citrus.db.models import Crop, Lot, Orchard, Tree
from citrus.domain.lots import lot_status

router = APIRouter(prefix="/metadata/v1", tags=["metadata"])

GRADES = {1: "A", 2: "B", 3: "C"}
STORAGE_CLASSES = {1: "Soğuk depo", 2: "Ortam sıcaklığı"}


def _token_id(raw: str, *, allow_hex: bool) -> int:
    """`42.json`, or for ERC-1155 the spec's 64-char hex `{id}` (`000...02a.json`)."""
    value = raw.removesuffix(".json")
    try:
        if allow_hex and len(value) == 64:
            return int(value, 16)
        return int(value)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown token") from exc


@router.get("/trees/{token}")
def tree_metadata(token: str, db: Db, settings: SettingsDep) -> dict[str, Any]:
    tree_id = _token_id(token, allow_hex=False)
    tree = db.get(Tree, tree_id)
    if tree is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "tree not found")
    crop = db.get(Crop, tree.crop_id)
    orchard = db.get(Orchard, tree.orchard_id)
    base = settings.public_base_url
    return {
        "name": tree_label(tree_id),
        "description": "Citrus simülasyon ağacı. Gerçek mülkiyet veya gelir hakkı vermez.",
        "external_url": f"{base}/trees/{tree_id}",
        "attributes": [
            {"trait_type": "Ürün", "value": crop.name if crop else None},
            {"trait_type": "Çeşit", "value": crop.variety if crop else None},
            {"trait_type": "Bahçe", "value": orchard.name if orchard else None},
            {"trait_type": "Bölge", "value": orchard.region if orchard else None},
            {"trait_type": "Dikim yılı", "value": tree.planting_year, "display_type": "number"},
            {"trait_type": "Tahmini verim (kg)", "value": tree.expected_yield_kg, "display_type": "number"},
        ],
        "properties": {
            "metadata_version": tree.metadata_version,
            "live": {
                "tree": f"{base}/trees/{tree_id}",
                "farm_operations": f"{base}/trees/{tree_id}/farm-operations",
            },
        },
    }


@router.get("/lots/{token}")
def lot_metadata(token: str, db: Db, settings: SettingsDep) -> dict[str, Any]:
    lot_id = _token_id(token, allow_hex=True)
    lot = db.get(Lot, lot_id)
    if lot is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "lot not found")
    crop = db.get(Crop, lot.crop_id)
    crop_name = f"{crop.name} ({crop.variety})" if crop else f"Ürün {lot.crop_id}"
    return {
        "name": f"{crop_name} · {GRADES.get(lot.grade, lot.grade)} · hafta {lot.harvest_week}",
        "description": "Citrus standart ürün partisi. 1 birim = 1 gram. Simülasyon ürünüdür.",
        "decimals": 0,
        "external_url": f"{settings.public_base_url}/lots/{lot_id}",
        "properties": {
            "crop_id": lot.crop_id,
            "grade": GRADES.get(lot.grade, str(lot.grade)),
            "location_id": lot.location_id,
            "harvest_week": lot.harvest_week,
            "storage": STORAGE_CLASSES.get(lot.storage_class, str(lot.storage_class)),
            "expiry_day": lot.expiry_day,
            "status": lot_status(today(db), lot.expiry_day, lot.total_supply),
            "unit": "g",
        },
    }
