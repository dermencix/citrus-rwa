"""NFT metadata versions (M2 review): a URL never changes its content. `/{id}.json` is the latest
version; `/{id}/v{n}.json` is fixed forever; changing data is only linked."""

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from citrus.db.models import Crop, MetadataDocument, SimClockState, Tree
from citrus.metadata.documents import canonical, content_hash
from citrus.metadata.store import publish_all
from tests.api.test_read_api import seed

BASE = "http://api.test"
HEX_LOT = format(1, "064x")


def published(db: Session) -> int:
    count = publish_all(db, BASE)
    db.commit()
    return count


def versions(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(MetadataDocument)) or 0


def test_publishing_is_idempotent(db: Session) -> None:
    seed(db)
    assert published(db) == 2  # tree 1 and lot 1
    assert published(db) == 0
    assert versions(db) == 2


def test_a_changed_trait_is_a_new_version_and_the_old_one_stays(client: TestClient, db: Session) -> None:
    seed(db)
    published(db)
    v1_tree = client.get("/metadata/v1/trees/1/v1.json").json()
    v1_lot = client.get(f"/metadata/v1/lots/{HEX_LOT}/v1.json").json()

    crop = db.get(Crop, 1)
    assert crop is not None
    crop.name = "Portakal (yeni ad)"  # part of both the tree's and the lot's document
    db.commit()
    assert published(db) == 2

    latest = client.get("/metadata/v1/trees/1.json").json()
    assert latest["properties"]["metadata_version"] == 2
    assert {"trait_type": "Ürün", "value": "Portakal (yeni ad)"} in latest["attributes"]
    assert client.get("/metadata/v1/trees/1/v2.json").json() == latest
    assert db.get(Tree, 1).metadata_version == 2  # type: ignore[union-attr]

    # Version 1 is unchanged, byte for byte.
    assert client.get("/metadata/v1/trees/1/v1.json").json() == v1_tree
    assert {"trait_type": "Ürün", "value": "Portakal"} in v1_tree["attributes"]
    assert client.get(f"/metadata/v1/lots/{HEX_LOT}/v1.json").json() == v1_lot
    assert client.get("/metadata/v1/lots/1.json").json()["properties"]["metadata_version"] == 2


def test_content_hash_names_the_document(client: TestClient, db: Session) -> None:
    seed(db)
    published(db)
    served = client.get("/metadata/v1/trees/1.json").json()
    properties = dict(served["properties"])
    digest = properties.pop("content_hash")
    assert properties.pop("metadata_version") == 1
    assert digest == content_hash({**served, "properties": properties})
    assert len(canonical(served)) > 0


def test_lot_document_does_not_change_with_the_day(client: TestClient, db: Session) -> None:
    """The lot's status used to be a field, so the same URL changed when the lot expired."""
    seed(db)  # lot 1 expires on day 134
    published(db)
    before = client.get("/metadata/v1/lots/1.json").json()
    assert "status" not in before["properties"]
    assert before["properties"]["live"] == {"lot": f"{BASE}/lots/1"}

    clock = db.get(SimClockState, 1)
    assert clock is not None
    clock.today = 500
    db.commit()
    assert published(db) == 0
    assert client.get("/lots/1").json()["status"] == "Expired"  # the live link has it
    assert client.get("/metadata/v1/lots/1.json").json() == before


def test_unknown_tokens_and_versions_are_404(client: TestClient, db: Session) -> None:
    seed(db)
    published(db)
    for path in (
        "/metadata/v1/trees/2.json",  # no such tree
        "/metadata/v1/trees/abc.json",
        f"/metadata/v1/trees/{2**256}.json",
        "/metadata/v1/trees/1/v2.json",  # not published (yet)
        "/metadata/v1/trees/1/v0.json",
        "/metadata/v1/trees/1/2.json",
        "/metadata/v1/trees/1/vx.json",
        "/metadata/v1/lots/2.json",
    ):
        assert client.get(path).status_code == 404, path


def test_unpublished_token_is_404_not_a_live_build(client: TestClient, db: Session) -> None:
    seed(db)
    assert client.get("/metadata/v1/trees/1.json").status_code == 404
