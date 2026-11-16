"""NFT metadata documents (design doc §7.5). Pure: a document depends only on the token's fixed
traits, so the same inputs give the same bytes and the same hash. Anything that changes over time
(owner, seasons, farm operations, a lot's expiry status) is a link to the API, never a field."""

import hashlib
import json
from typing import Any

from citrus.db.models import Crop, Lot, Orchard, Tree

GRADES = {1: "A", 2: "B", 3: "C"}
STORAGE_CLASSES = {1: "Soğuk depo", 2: "Ortam sıcaklığı"}


def tree_label(tree_id: int) -> str:
    return f"TREE-{tree_id:04d}"


def canonical(document: dict[str, Any]) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def content_hash(document: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(document)).hexdigest()


def tree_document(tree: Tree, crop: Crop | None, orchard: Orchard | None, base_url: str) -> dict[str, Any]:
    tree_id = tree.tree_id
    return {
        "name": tree_label(tree_id),
        "description": "Citrus simülasyon ağacı. Gerçek mülkiyet veya gelir hakkı vermez.",
        "external_url": f"{base_url}/trees/{tree_id}",
        "attributes": [
            {"trait_type": "Ürün", "value": crop.name if crop else None},
            {"trait_type": "Çeşit", "value": crop.variety if crop else None},
            {"trait_type": "Bahçe", "value": orchard.name if orchard else None},
            {"trait_type": "Bölge", "value": orchard.region if orchard else None},
            {"trait_type": "Dikim yılı", "value": tree.planting_year, "display_type": "number"},
            {"trait_type": "Tahmini verim (kg)", "value": tree.expected_yield_kg, "display_type": "number"},
        ],
        "properties": {
            "live": {
                "tree": f"{base_url}/trees/{tree_id}",
                "farm_operations": f"{base_url}/trees/{tree_id}/farm-operations",
            },
        },
    }


def lot_document(lot: Lot, crop: Crop | None, base_url: str) -> dict[str, Any]:
    """Only the lot's on-chain spec, which never changes; its status (active/expired/empty) depends
    on the day and is read from the live link."""
    crop_name = f"{crop.name} ({crop.variety})" if crop else f"Ürün {lot.crop_id}"
    return {
        "name": f"{crop_name} · {GRADES.get(lot.grade, lot.grade)} · hafta {lot.harvest_week}",
        "description": "Citrus standart ürün partisi. 1 birim = 1 gram. Simülasyon ürünüdür.",
        "decimals": 0,
        "external_url": f"{base_url}/lots/{lot.lot_id}",
        "properties": {
            "crop_id": lot.crop_id,
            "grade": GRADES.get(lot.grade, str(lot.grade)),
            "location_id": lot.location_id,
            "harvest_week": lot.harvest_week,
            "storage": STORAGE_CLASSES.get(lot.storage_class, str(lot.storage_class)),
            "expiry_day": lot.expiry_day,
            "unit": "g",
            "live": {"lot": f"{base_url}/lots/{lot.lot_id}"},
        },
    }
