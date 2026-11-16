from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from citrus.api import schemas
from citrus.api.deps import Db, IdPath, require_role
from citrus.api.views import tree_label, tree_season_out, wei
from citrus.db.models import Crop, CropFreeze, FarmOperation, Tree, TreeOwnership, TreeSeason

router = APIRouter(prefix="/trees", tags=["trees"])


def _tree_out(db: Db, tree_id: int) -> schemas.TreeOut | None:
    tree = db.get(Tree, tree_id)
    ownership = db.get(TreeOwnership, tree_id)
    if tree is None and ownership is None:
        return None
    crop_id = tree.crop_id if tree else ownership.crop_id if ownership else None
    crop = db.get(Crop, crop_id) if crop_id else None
    freeze = db.get(CropFreeze, crop_id) if crop_id else None
    seasons = db.scalars(
        select(TreeSeason).where(TreeSeason.tree_id == tree_id).order_by(TreeSeason.season_id)
    )
    return schemas.TreeOut(
        tree_id=tree_id,
        label=tree_label(tree_id),
        crop=schemas.CropOut(crop_id=crop.crop_id, code=crop.code, name=crop.name, variety=crop.variety)
        if crop
        else None,
        orchard_id=tree.orchard_id if tree else None,
        planting_year=tree.planting_year if tree else None,
        expected_yield_kg=tree.expected_yield_kg if tree else None,
        owner=ownership.owner if ownership else None,
        transfers_frozen=bool(freeze and freeze.frozen),
        seasons=[tree_season_out(ts) for ts in seasons],
    )


@router.get("")
def list_trees(db: Db) -> list[schemas.TreeOut]:
    ids = set(db.scalars(select(Tree.tree_id))) | set(db.scalars(select(TreeOwnership.tree_id)))
    return [out for tree_id in sorted(ids) if (out := _tree_out(db, tree_id)) is not None]


@router.get("/{tree_id}")
def get_tree(tree_id: IdPath, db: Db) -> schemas.TreeOut:
    out = _tree_out(db, tree_id)
    if out is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "tree not found")
    return out


def _operation_out(op: FarmOperation) -> schemas.FarmOperationOut:
    return schemas.FarmOperationOut(
        id=op.id,
        tree_id=op.tree_id,
        day=op.day,
        operation_type=op.operation_type,
        quantity=op.quantity,
        cost_wei=wei(op.cost_wei),
        notes=op.notes,
        evidence_ref=op.evidence_ref,
        created_by=op.created_by,
        created_at=op.created_at,
    )


@router.get("/{tree_id}/farm-operations")
def list_operations(tree_id: IdPath, db: Db) -> list[schemas.FarmOperationOut]:
    ops = db.scalars(
        select(FarmOperation)
        .where(FarmOperation.tree_id == tree_id)
        .order_by(FarmOperation.day, FarmOperation.id)
    )
    return [_operation_out(op) for op in ops]


@router.post("/{tree_id}/farm-operations", status_code=status.HTTP_201_CREATED)
def add_operation(
    tree_id: IdPath,
    body: schemas.FarmOperationIn,
    db: Db,
    producer: Annotated[str, Depends(require_role("PRODUCER_ROLE"))],
) -> schemas.FarmOperationOut:
    if db.get(Tree, tree_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "tree not found")
    op = FarmOperation(
        tree_id=tree_id,
        day=body.day,
        operation_type=body.operation_type,
        quantity=body.quantity,
        cost_wei=Decimal(body.cost_wei),
        notes=body.notes,
        evidence_ref=body.evidence_ref,
        created_by=producer,
    )
    db.add(op)
    db.flush()
    db.refresh(op)
    return _operation_out(op)
