"""NFT metadata (design doc §7.5). Read-only: documents are published as immutable versions by
`citrus seed` / `citrus simulate` (trees) and the indexer (lots).

- `/metadata/v1/trees/42.json` (the contract's tokenURI): the latest version of a token that exists.
- `/metadata/v1/trees/42/v3.json`: exactly version 3, the same bytes forever.

`v1` in the path is the document schema; `properties.metadata_version` and `content_hash` name the
content. Data that changes (owner, seasons, lot status) is linked under `properties.live`.
"""

from typing import Any

from fastapi import APIRouter, HTTPException, status

from citrus.api.deps import Db
from citrus.api.paging import UINT256_MAX
from citrus.db.models import Lot, MetadataDocument, Tree
from citrus.metadata.store import LOT, TREE, document

router = APIRouter(prefix="/metadata/v1", tags=["metadata"])


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "unknown token")


def _token_id(raw: str, *, allow_hex: bool) -> int:
    """`42`, or for ERC-1155 the spec's 64-char hex `{id}` (`000...02a`)."""
    try:
        value = int(raw, 16) if allow_hex and len(raw) == 64 else int(raw)
    except ValueError as exc:
        raise _not_found() from exc
    if not 0 <= value <= UINT256_MAX:
        raise _not_found()
    return value


def _version(raw: str) -> int:
    """`v3.json` -> 3."""
    value = raw.removesuffix(".json")
    if not value.startswith("v") or not value[1:].isdigit() or not 1 <= int(value[1:]) <= 2**31 - 1:
        raise _not_found()
    return int(value[1:])


def _out(row: MetadataDocument | None) -> dict[str, Any]:
    if row is None:
        raise _not_found()
    out = dict(row.document)
    out["properties"] = {
        **out.get("properties", {}),
        "metadata_version": row.version,
        "content_hash": row.content_hash,
    }
    return out


@router.get("/trees/{token}")
def tree_metadata(token: str, db: Db) -> dict[str, Any]:
    tree_id = _token_id(token.removesuffix(".json"), allow_hex=False)
    if db.get(Tree, tree_id) is None:
        raise _not_found()
    return _out(document(db, TREE, tree_id))


@router.get("/trees/{token}/{version}")
def tree_metadata_version(token: str, version: str, db: Db) -> dict[str, Any]:
    return _out(document(db, TREE, _token_id(token, allow_hex=False), _version(version)))


@router.get("/lots/{token}")
def lot_metadata(token: str, db: Db) -> dict[str, Any]:
    lot_id = _token_id(token.removesuffix(".json"), allow_hex=True)
    if db.get(Lot, lot_id) is None:
        raise _not_found()
    return _out(document(db, LOT, lot_id))


@router.get("/lots/{token}/{version}")
def lot_metadata_version(token: str, version: str, db: Db) -> dict[str, Any]:
    return _out(document(db, LOT, _token_id(token, allow_hex=True), _version(version)))
