"""Loads a scenario YAML into the off-chain tables. Safe to run repeatedly (upsert)."""

from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel
from sqlalchemy import delete
from sqlalchemy.orm import Session

from citrus.db.models import Actor, Crop, Orchard, Scenario, Tree
from citrus.metadata.store import publish_all


class CropSpec(BaseModel):
    id: int
    code: str
    name: str
    variety: str


class OrchardSpec(BaseModel):
    id: int
    name: str
    location_id: int
    region: str
    producer: str


class TreeSpec(BaseModel):
    id: int
    orchard: int
    crop: int
    planting_year: int
    expected_yield_kg: int


ActorKind = Literal["market_maker", "bot"]  # simulation bots; a person or a role has none


class ActorSpec(BaseModel):
    index: int
    key: str
    label: str
    hint: str
    address: str
    kind: ActorKind | None = None


class ScenarioSpec(BaseModel):
    name: str
    start_date: date
    crops: list[CropSpec]
    orchards: list[OrchardSpec]
    trees: list[TreeSpec]
    actors: list[ActorSpec] = []


def load_scenario(path: Path) -> ScenarioSpec:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return ScenarioSpec.model_validate(data)


def seed_actors(s: Session, actors: list[ActorSpec]) -> None:
    """Replaces the actor list: a different scenario may name the same Anvil accounts differently."""
    s.execute(delete(Actor))
    for a in actors:
        s.add(
            Actor(
                address=a.address.lower(),
                key=a.key,
                label=a.label,
                hint=a.hint,
                anvil_index=a.index,
                kind=a.kind,
            )
        )
    s.flush()


def seed(s: Session, spec: ScenarioSpec, base_url: str) -> None:
    s.merge(Scenario(id=1, name=spec.name, start_date=spec.start_date))
    seed_actors(s, spec.actors)
    for c in spec.crops:
        s.merge(Crop(crop_id=c.id, code=c.code, name=c.name, variety=c.variety))
    for o in spec.orchards:
        s.merge(
            Orchard(
                orchard_id=o.id,
                name=o.name,
                location_id=o.location_id,
                region=o.region,
                producer_address=o.producer.lower(),
            )
        )
    s.flush()
    for t in spec.trees:
        s.merge(
            Tree(
                tree_id=t.id,
                orchard_id=t.orchard,
                crop_id=t.crop,
                planting_year=t.planting_year,
                expected_yield_kg=t.expected_yield_kg,
            )
        )
    s.flush()
    # A changed trait (or crop/orchard name) becomes a new metadata version, never an edit.
    publish_all(s, base_url)
