from collections import defaultdict
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select, union

from citrus.api import schemas
from citrus.api.deps import Db, IdPath, SettingsDep, require_role
from citrus.api.history import history, tree_filter
from citrus.api.paging import PageDep
from citrus.api.views import normalize_address, tree_label, tree_season_out, wei
from citrus.db.models import Crop, CropFreeze, FarmOperation, Tree, TreeOwnership, TreeSeason

router = APIRouter(prefix="/trees", tags=["trees"])


def _crop_out(crop: Crop) -> schemas.CropOut:
    return schemas.CropOut(crop_id=crop.crop_id, code=crop.code, name=crop.name, variety=crop.variety)


def _trees_out(db: Db, tree_ids: list[int]) -> list[schemas.TreeOut]:
    """A fixed number of queries for any number of trees (was five per tree)."""
    if not tree_ids:
        return []
    trees = {t.tree_id: t for t in db.scalars(select(Tree).where(Tree.tree_id.in_(tree_ids)))}
    owners = {
        o.tree_id: o for o in db.scalars(select(TreeOwnership).where(TreeOwnership.tree_id.in_(tree_ids)))
    }
    crops = {c.crop_id: c for c in db.scalars(select(Crop))}
    freezes = {f.crop_id: f for f in db.scalars(select(CropFreeze))}
    seasons: dict[int, list[TreeSeason]] = defaultdict(list)
    for ts in db.scalars(
        select(TreeSeason)
        .where(TreeSeason.tree_id.in_(tree_ids))
        .order_by(TreeSeason.tree_id, TreeSeason.season_id)
    ):
        seasons[ts.tree_id].append(ts)

    out = []
    for tree_id in tree_ids:
        tree, ownership = trees.get(tree_id), owners.get(tree_id)
        if tree is None and ownership is None:
            continue
        crop_id = tree.crop_id if tree else ownership.crop_id if ownership else None
        crop = crops.get(crop_id) if crop_id else None
        freeze = freezes.get(crop_id) if crop_id else None
        out.append(
            schemas.TreeOut(
                tree_id=tree_id,
                label=tree_label(tree_id),
                crop=_crop_out(crop) if crop else None,
                orchard_id=tree.orchard_id if tree else None,
                planting_year=tree.planting_year if tree else None,
                expected_yield_kg=tree.expected_yield_kg if tree else None,
                owner=ownership.owner if ownership else None,
                transfers_frozen=bool(freeze and freeze.frozen),
                seasons=[tree_season_out(ts) for ts in seasons[tree_id]],
            )
        )
    return out


@router.get("")
def list_trees(
    db: Db,
    page: PageDep,
    owner: str | None = None,
    crop: Annotated[int | None, Query(ge=0, le=65_535)] = None,
    orchard: Annotated[int | None, Query(ge=0, le=2**31 - 1)] = None,
) -> list[schemas.TreeOut]:
    """`owner` is the on-chain owner; `crop` comes from the chain when the tree is minted, else
    from the registry. Ordered by tree id."""
    # A tree is known from the off-chain registry, the chain, or both.
    known = union(select(Tree.tree_id.label("tree_id")), select(TreeOwnership.tree_id)).subquery()
    query = (
        select(known.c.tree_id)
        .outerjoin(Tree, Tree.tree_id == known.c.tree_id)
        .outerjoin(TreeOwnership, TreeOwnership.tree_id == known.c.tree_id)
    )
    if owner is not None:
        query = query.where(TreeOwnership.owner == normalize_address(owner))
    if crop is not None:
        query = query.where(func.coalesce(TreeOwnership.crop_id, Tree.crop_id) == crop)
    if orchard is not None:
        query = query.where(Tree.orchard_id == orchard)
    if (after := page.after_id()) is not None:
        query = query.where(known.c.tree_id > after)
    ids = page.take(db.scalars(query.order_by(known.c.tree_id).limit(page.fetch)).all(), str)
    return _trees_out(db, list(ids))


@router.get("/{tree_id}")
def get_tree(tree_id: IdPath, db: Db) -> schemas.TreeOut:
    out = _trees_out(db, [tree_id])
    if not out:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "tree not found")
    return out[0]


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


@router.get("/{tree_id}/history")
def tree_history(
    tree_id: IdPath, db: Db, settings: SettingsDep, page: PageDep
) -> list[schemas.HistoryEntryOut]:
    """Mint, transfers, season rights, harvest days, reports and listings of the tree. Chain
    order; the cursor is `block-logIndex`."""
    if db.get(Tree, tree_id) is None and db.get(TreeOwnership, tree_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "tree not found")
    rows = history(db, settings.chain_id, tree_filter(db, tree_id), page.after_event(), page.fetch)
    return page.take(rows, lambda e: f"{e.block_number}-{e.log_index}")
