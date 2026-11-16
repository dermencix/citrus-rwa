"""Publishing metadata documents: a new immutable version only when the content changed."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from citrus.db.models import Crop, Lot, MetadataDocument, Orchard, Tree
from citrus.metadata.documents import content_hash, lot_document, tree_document

TREE, LOT = "tree", "lot"


def _latest(s: Session, kind: str) -> dict[int, tuple[int, str]]:
    """token id -> (latest version, its hash)."""
    out: dict[int, tuple[int, str]] = {}
    rows = s.execute(
        select(MetadataDocument.token_id, MetadataDocument.version, MetadataDocument.content_hash)
        .where(MetadataDocument.kind == kind)
        .order_by(MetadataDocument.token_id, MetadataDocument.version)
    )
    for token_id, version, digest in rows:
        out[token_id] = (version, digest)
    return out


def _publish(s: Session, kind: str, documents: dict[int, dict[str, Any]]) -> dict[int, int]:
    """Stores a new version for every document whose content differs from the latest one; returns
    token id -> current version for all of them."""
    latest = _latest(s, kind)
    current: dict[int, int] = {}
    for token_id, document in documents.items():
        digest = content_hash(document)
        version, last_digest = latest.get(token_id, (0, None))
        if digest != last_digest:
            version += 1
            # Two publishers (seed and the indexer) may race for the same version: the loser's
            # identical row is dropped; a different one waits for the next publish.
            s.execute(
                insert(MetadataDocument)
                .values(kind=kind, token_id=token_id, version=version, content_hash=digest, document=document)
                .on_conflict_do_nothing()
            )
        current[token_id] = version
    return current


def publish_trees(s: Session, base_url: str) -> int:
    """Called by whatever writes trees, crops or orchards (`citrus seed`, `citrus simulate`)."""
    crops = {c.crop_id: c for c in s.scalars(select(Crop))}
    orchards = {o.orchard_id: o for o in s.scalars(select(Orchard))}
    trees = list(s.scalars(select(Tree)))
    before = _latest(s, TREE)
    documents = {
        t.tree_id: tree_document(t, crops.get(t.crop_id), orchards.get(t.orchard_id), base_url) for t in trees
    }
    current = _publish(s, TREE, documents)
    for t in trees:
        t.metadata_version = current[t.tree_id]
    s.flush()
    return sum(1 for k, v in current.items() if before.get(k, (0, ""))[0] != v)


def publish_lots(s: Session, base_url: str) -> int:
    """Called by the indexer after projecting (lots appear on chain) and by `citrus seed` (crop
    names are part of a lot's document)."""
    crops = {c.crop_id: c for c in s.scalars(select(Crop))}
    before = _latest(s, LOT)
    lots = s.scalars(select(Lot))
    documents = {lot.lot_id: lot_document(lot, crops.get(lot.crop_id), base_url) for lot in lots}
    current = _publish(s, LOT, documents)
    s.flush()
    return sum(1 for k, v in current.items() if before.get(k, (0, ""))[0] != v)


def publish_all(s: Session, base_url: str) -> int:
    return publish_trees(s, base_url) + publish_lots(s, base_url)


def document(s: Session, kind: str, token_id: int, version: int | None = None) -> MetadataDocument | None:
    """The given version, or the latest one."""
    query = select(MetadataDocument).where(
        MetadataDocument.kind == kind, MetadataDocument.token_id == token_id
    )
    if version is not None:
        query = query.where(MetadataDocument.version == version)
    return s.scalars(query.order_by(MetadataDocument.version.desc()).limit(1)).first()
