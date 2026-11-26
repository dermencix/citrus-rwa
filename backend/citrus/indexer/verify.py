"""Compares projection tables with contract state via eth_call (ADR-0001).

Two directions are checked:
- every projection row matches the chain;
- every row that SHOULD exist does: identities come from the contracts' counters (seasons, reports,
  listings, lots) or, where there is no counter, from the raw events (roles, balances, trees,
  approvals, epochs, Hal products, feed prices), and per-day capacity is compared for every window day.

All chain reads are pinned to one block: the indexer's last ingested block. The comparison is only
meaningful if that block is still canonical and every stored event up to it has been projected;
otherwise the report says so (`not_comparable`) instead of mixing different moments of a moving chain.

The result is a diagnosis, not a repair: each difference names its group (ownership, balance,
capacity, authority, ...), only the fields that differ, the projection row it concerns (table, key and
API path) and the last stored event touching that object, so the next step is one lookup, not a
search through tables. Nothing is written.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import ColumnElement, and_, func, or_, select, tuple_, type_coerce
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session
from web3 import Web3
from web3.exceptions import ContractLogicError

from citrus.api.history import lot_filter, tree_filter
from citrus.chain.registry import CONTRACT_NAMES, Registry, call_batched, chain_id_cached
from citrus.db.models import (
    ChainEvent,
    Claimable,
    CropFreeze,
    HalDailyFill,
    HalProduct,
    HarvestReport,
    IndexerState,
    Listing,
    Lot,
    LotBalance,
    OperatorApproval,
    OracleConfig,
    PriceFeedLatest,
    ProducerAgreement,
    RoleAssignment,
    Season,
    SeasonDayCapacity,
    SellerEpoch,
    SimAllowance,
    SimBalance,
    SimClockState,
    SpotEpoch,
    SpotFee,
    SpotOrderState,
    TreeOwnership,
    TreeSeason,
)
from citrus.indexer.handlers import ZERO_ADDRESS
from citrus.indexer.handlers.market import ASSET_TYPES
from citrus.indexer.handlers.seasons import AGREEMENT_KINDS, SEASON_STATES
from citrus.indexer.ingest import _chain_hash

REPORT_STATUSES = ["None", "Pending", "Approved", "Rejected"]
TOKEN_CONTRACTS = {"tree": "CitrusTreeNFT", "harvest": "CitrusHarvestToken"}
MISSING = object()  # a chain read that reverted (e.g. ownerOf of a burned tree)

# Report order. A check belongs to exactly one group; a row whose fields span groups (a tree's owner
# and its approval) is checked once per group.
GROUPS = (
    "clock",  # SimClock day
    "authority",  # roles, operator and token approvals, SIM allowances, seller epochs, oracle wiring
    "ownership",  # tree owners, season beneficiaries, crop freezes
    "balance",  # SIM, lot balances and supply, approved/claimed/claimable grams
    "capacity",  # planned trees per day and per season, harvest days, Hal daily fills
    "season",  # season state and configuration, counts
    "lot",  # lot specs, counts
    "report",  # harvest reports
    "listing",  # marketplace listings
    "hal",  # Hal product configuration
    "feed",  # price feed latest values
    "spot",  # spot exchange: filled and cancelled orders, trader epochs
)
Group = Literal[
    "clock",
    "authority",
    "ownership",
    "balance",
    "capacity",
    "season",
    "lot",
    "report",
    "listing",
    "hal",
    "feed",
    "spot",
]
Status = Literal["match", "differences", "not_comparable"]
EventFilter = Callable[[], ColumnElement[bool]]

ARGS = type_coerce(ChainEvent.args, JSONB)


@dataclass(frozen=True)
class Record:
    """The projection row a difference concerns (absent rows are named by the key they would have)."""

    table: str
    key: dict[str, Any]
    api: str | None = None


@dataclass(frozen=True)
class LastEvent:
    """The newest stored event touching the object, up to the verified block."""

    block_number: int
    log_index: int
    tx_hash: str
    contract: str
    event: str


@dataclass(frozen=True)
class Difference:
    group: Group
    subject: str
    fields: dict[str, tuple[Any, Any]]  # only the differing fields: name -> (db, chain)
    record: Record | None
    last_event: LastEvent | None

    def line(self) -> str:
        parts = "; ".join(
            f"{name} db={_shown(db)} chain={_shown(chain)}" for name, (db, chain) in self.fields.items()
        )
        return f"[{self.group}] {self.subject}: {parts}"


@dataclass
class GroupCount:
    checked: int = 0
    differences: int = 0


@dataclass
class VerifyReport:
    chain_id: int
    status: Status
    reason: str | None = None
    deployment_id: str | None = None
    block: int | None = None
    block_hash: str | None = None
    contracts: dict[str, str] = field(default_factory=dict)
    groups: dict[str, GroupCount] = field(default_factory=lambda: {g: GroupCount() for g in GROUPS})
    differences: list[Difference] = field(default_factory=list)

    @property
    def checked(self) -> int:
        return sum(g.checked for g in self.groups.values())

    def lines(self) -> list[str]:
        """One line per problem; empty means the database matches the chain."""
        if self.status == "not_comparable":
            return [self.reason or "not comparable"]
        return [d.line() for d in self.differences]

    def to_json(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "chain_id": self.chain_id,
            "deployment_id": self.deployment_id,
            "block": self.block,
            "block_hash": self.block_hash,
            "contracts": self.contracts,
            "checked": self.checked,
            "differences_count": len(self.differences),
            "groups": {
                name: {"checked": g.checked, "differences": g.differences} for name, g in self.groups.items()
            },
            "differences": [
                {
                    "group": d.group,
                    "subject": d.subject,
                    "fields": {
                        name: {"db": _plain(db), "chain": _plain(chain)}
                        for name, (db, chain) in d.fields.items()
                    },
                    "record": None
                    if d.record is None
                    else {"table": d.record.table, "key": _plain(d.record.key), "api": d.record.api},
                    "last_event": None if d.last_event is None else vars(d.last_event),
                }
                for d in self.differences
            ],
        }


def _shown(value: Any) -> str:
    """Text form: whole Decimals (wei columns) as plain integers, everything else as repr."""
    if isinstance(value, Decimal) and value == value.to_integral_value():
        value = int(value)
    return repr(value)


def _plain(value: Any) -> Any:
    """JSON-safe: integers beyond 2^53 (wei, large ids) as decimal strings, like the API."""
    if isinstance(value, bool) or value is None or isinstance(value, str | float):
        return value
    if isinstance(value, int):
        return value if abs(value) <= 2**53 else str(value)
    if isinstance(value, Decimal):
        return _plain(int(value)) if value == value.to_integral_value() else str(value)
    if isinstance(value, bytes):
        return "0x" + value.hex()
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return str(value)


def _event(contract: str | Iterable[str], *names: str) -> ColumnElement[bool]:
    contracts = [contract] if isinstance(contract, str) else list(contract)
    cond = ChainEvent.contract.in_(contracts)
    return and_(cond, ChainEvent.event_name.in_(names)) if names else cond


def _has(**args: object) -> ColumnElement[bool]:
    """JSONB containment on the stored args (integers are stored as decimal strings)."""
    return ARGS.contains({k: str(v) if isinstance(v, int) else v for k, v in args.items()})


def verify(s: Session, registry: Registry) -> list[str]:
    """Returns a human-readable line per mismatch; empty means the database matches the chain."""
    return verify_report(s, registry).lines()


def verify_report(s: Session, registry: Registry) -> VerifyReport:
    with chain_id_cached(registry.w3):
        return _verify_report(s, registry)


def _verify_report(s: Session, registry: Registry) -> VerifyReport:
    chain_id = registry.deployment.chain_id
    report = VerifyReport(
        chain_id=chain_id,
        status="match",
        contracts={name: address.lower() for name, address in registry.deployment.addresses.items()},
    )
    state = s.get(IndexerState, chain_id)
    if state is None or state.last_ingested_block is None:
        report.status, report.reason = "not_comparable", "indexer has not ingested any block yet"
        return report
    pinned = state.last_ingested_block
    report.block, report.block_hash = pinned, state.last_ingested_hash
    if state.start_block_hash:
        report.deployment_id = f"{chain_id}:{state.start_block_hash}"
    if _chain_hash(registry, pinned) != state.last_ingested_hash:
        report.status = "not_comparable"
        report.reason = f"indexed block {pinned} is no longer on the chain (reorg not processed yet)"
        return report
    behind = s.scalar(
        select(func.count())
        .select_from(ChainEvent)
        .where(
            ChainEvent.chain_id == chain_id,
            ChainEvent.block_number <= pinned,
            tuple_(ChainEvent.block_number, ChainEvent.log_index)
            > tuple_(state.projected_block, state.projected_log_index),
        )
    )
    if behind:
        report.status = "not_comparable"
        report.reason = f"{behind} stored event(s) up to block {pinned} are not projected yet"
        return report

    def last_event(where: EventFilter) -> LastEvent | None:
        row = s.execute(
            select(ChainEvent)
            .where(ChainEvent.chain_id == chain_id, ChainEvent.block_number <= pinned, where())
            .order_by(ChainEvent.block_number.desc(), ChainEvent.log_index.desc())
            .limit(1)
        ).scalar_one_or_none()
        if row is None:
            return None
        return LastEvent(row.block_number, row.log_index, row.tx_hash, row.contract, row.event_name)

    def check(
        group: Group,
        subject: str,
        fields: dict[str, tuple[Any, Any]],
        record: Record | None = None,
        events: EventFilter | None = None,
    ) -> None:
        count = report.groups[group]
        count.checked += 1
        differing = {name: pair for name, pair in fields.items() if pair[0] != pair[1]}
        if differing:
            count.differences += 1
            found = last_event(events) if events is not None else None
            report.differences.append(Difference(group, subject, differing, record, found))

    def at(fn: Any) -> Any:
        return fn.call(block_identifier=pinned)

    def at_all(fns: Sequence[Any]) -> list[Any]:
        """Reads many contract functions at the pinned block in JSON-RPC batches, in order."""
        return call_batched(registry.w3, fns, pinned)

    def at_each(fns: Sequence[Any]) -> list[Any]:
        """Like at_all, but a call that reverts gives MISSING instead of failing: one revert fails
        the whole batch, so such a batch is read again call by call (rare: burned trees)."""
        try:
            return at_all(fns)
        except ContractLogicError:
            out: list[Any] = []
            for fn in fns:
                try:
                    out.append(at(fn))
                except ContractLogicError:
                    out.append(MISSING)
            return out

    def events(contract: str, *names: str) -> Iterable[dict[str, Any]]:
        rows = s.scalars(
            select(ChainEvent.args).where(
                ChainEvent.chain_id == chain_id,
                ChainEvent.contract == contract,
                ChainEvent.event_name.in_(names),
            )
        )
        return list(rows)

    clock = registry.contract("SimClock")
    sim = registry.contract("MockSIM")
    trees = registry.contract("CitrusTreeNFT")
    harvest = registry.contract("CitrusHarvestToken")
    seasons = registry.contract("CitrusSeasonManager")
    market = registry.contract("CitrusMarketplace")
    hal = registry.contract("HalBuyer")
    feed = registry.contract("CitrusPriceFeed")
    spot = registry.contract("CitrusSpotSettlement")
    cs = Web3.to_checksum_address

    clock_state = s.get(SimClockState, 1)
    check(
        "clock",
        "clock",
        {"today": (clock_state.today if clock_state else 0, at(clock.functions.today()))},
        Record("sim_clock", {"id": 1}, "/clock"),
        lambda: _event("SimClock", "DayAdvanced"),
    )

    # ---------------------------------------------------------------- roles
    roles = {(r.contract, r.role, r.account) for r in s.scalars(select(RoleAssignment))}
    candidates = set(roles)
    for contract in CONTRACT_NAMES:
        for a in events(contract, "RoleGranted", "RoleRevoked"):
            candidates.add((contract, a["role"], a["account"]))
    role_keys = sorted(candidates)
    granted = at_all([registry.contract(c).functions.hasRole(r, cs(a)) for c, r, a in role_keys])
    for (contract, role, account), has in zip(role_keys, granted, strict=True):
        check(
            "authority",
            f"role {contract} {role} {account}",
            {"granted": ((contract, role, account) in roles, has)},
            Record("role_assignments", {"contract": contract, "role": role, "account": account}),
            lambda c=contract, r=role, a=account: and_(
                _event(c, "RoleGranted", "RoleRevoked"), _has(role=r, account=a)
            ),
        )

    # ---------------------------------------------------------------- SIM
    sim_rows = {r.account: int(r.balance) for r in s.scalars(select(SimBalance))}
    accounts = set(sim_rows)
    for a in events("MockSIM", "Transfer"):
        accounts.update({a["from"], a["to"]})
    accounts.discard(ZERO_ADDRESS)
    account_list = sorted(accounts)
    sim_chain = at_all([sim.functions.balanceOf(cs(a)) for a in account_list])
    for account, sim_balance in zip(account_list, sim_chain, strict=True):
        check(
            "balance",
            f"SIM balance {account}",
            {"balance": (sim_rows.get(account, 0), sim_balance)},
            Record("sim_balances", {"account": account}, f"/accounts/{account}/portfolio"),
            lambda a=account: and_(_event("MockSIM", "Transfer"), or_(_has(**{"from": a}), _has(to=a))),
        )
    check(
        "balance",
        "SIM totalSupply",
        {"total_supply": (sum(sim_rows.values()), at(sim.functions.totalSupply()))},
        Record("sim_balances", {}, "/sim/supply"),
        lambda: _event("MockSIM", "Transfer"),
    )

    # ---------------------------------------------------------------- trees
    tree_rows = {r.tree_id: r for r in s.scalars(select(TreeOwnership))}
    tree_ids = set(tree_rows)
    for a in events("CitrusTreeNFT", "Transfer", "TreeMinted"):
        tree_ids.add(int(a.get("tokenId", a.get("treeId", 0))))
    tree_ids.discard(0)
    tree_list = sorted(tree_ids)
    owners = dict(zip(tree_list, at_each([trees.functions.ownerOf(t) for t in tree_list]), strict=True))
    tree_detail_ids = [t for t in tree_list if owners[t] is not MISSING and t in tree_rows]
    tree_detail = at_all(
        [
            fn
            for t in tree_detail_ids
            for fn in (
                trees.functions.cropOf(t),
                trees.functions.transferCount(t),
                trees.functions.getApproved(t),
            )
        ]
    )
    tree_chain = {t: tree_detail[3 * i : 3 * i + 3] for i, t in enumerate(tree_detail_ids)}
    for tree_id in tree_list:
        row = tree_rows.get(tree_id)
        record = Record("tree_ownership", {"tree_id": tree_id}, f"/trees/{tree_id}")
        tree_events: EventFilter = lambda t=tree_id: tree_filter(s, t)  # noqa: E731
        if owners[tree_id] is MISSING:  # burned or never minted: no row expected
            check("ownership", f"tree {tree_id}", {"exists": (row is not None, False)}, record, tree_events)
            continue
        owner = owners[tree_id].lower()
        if row is None:
            check("ownership", f"tree {tree_id}", {"owner": (None, owner)}, record, tree_events)
            continue
        crop_of, transfer_count, approved = tree_chain[tree_id]
        check(
            "ownership",
            f"tree {tree_id}",
            {
                "owner": (row.owner, owner),
                "crop_id": (row.crop_id, crop_of),
                "transfer_count": (row.transfer_count, transfer_count),
            },
            record,
            tree_events,
        )
        check(
            "authority",
            f"tree {tree_id} approval",
            {"approved": (row.approved or ZERO_ADDRESS, approved.lower())},
            record,
            lambda t=tree_id: or_(
                and_(_event("CitrusTreeNFT", "Approval"), _has(tokenId=t)),
                and_(_event("CitrusTreeNFT", "Transfer"), _has(tokenId=t)),
            ),
        )
    freezes = {r.crop_id: r for r in s.scalars(select(CropFreeze))}
    crops = set(freezes) | {int(a["cropId"]) for a in events("CitrusTreeNFT", "CropFrozenSet")}
    crop_list = sorted(crops)
    crop_chain = at_all(
        [fn for c in crop_list for fn in (trees.functions.cropFrozen(c), trees.functions.snapshotCount(c))]
    )
    for i, crop_id in enumerate(crop_list):
        row = freezes.get(crop_id)
        frozen, snapshot_count = crop_chain[2 * i : 2 * i + 2]
        check(
            "ownership",
            f"crop {crop_id} freeze",
            {
                "frozen": (row.frozen if row else False, frozen),
                "snapshot_count": (row.snapshot_count if row else 0, snapshot_count),
            },
            Record("crop_freezes", {"crop_id": crop_id}),
            lambda c=crop_id: and_(_event("CitrusTreeNFT", "CropFrozenSet"), _has(cropId=c)),
        )

    # ---------------------------------------------------------------- operator approvals
    approvals = {(r.token, r.owner, r.operator): r.approved for r in s.scalars(select(OperatorApproval))}
    pairs = set(approvals)
    for token, contract in TOKEN_CONTRACTS.items():
        for a in events(contract, "ApprovalForAll"):
            pairs.add((token, a.get("owner") or a["account"], a["operator"]))
    pair_list = sorted(pairs)
    pair_chain = at_all(
        [
            registry.contract(TOKEN_CONTRACTS[t]).functions.isApprovedForAll(cs(o), cs(op))
            for t, o, op in pair_list
        ]
    )
    for (token, owner, operator), chain in zip(pair_list, pair_chain, strict=True):
        check(
            "authority",
            f"{token} approval {owner} -> {operator}",
            {"approved": (approvals.get((token, owner, operator), False), chain)},
            Record("operator_approvals", {"token": token, "owner": owner, "operator": operator}),
            lambda c=TOKEN_CONTRACTS[token], o=owner, op=operator: and_(
                _event(c, "ApprovalForAll"),
                _has(operator=op),
                or_(_has(owner=o), _has(account=o)),
            ),
        )

    # ---------------------------------------------------------------- lots and balances
    lot_rows = {r.lot_id: r for r in s.scalars(select(Lot))}
    lot_count = at(harvest.functions.lotCount())
    check(
        "lot",
        "lot count",
        {"count": (len(lot_rows), lot_count)},
        Record("lots", {}),
        lambda: _event("CitrusHarvestToken", "LotCreated"),
    )
    lot_supply = harvest.get_function_by_signature("totalSupply(uint256)")
    lot_ids = range(1, lot_count + 1)
    lot_reads = at_all(
        [
            fn
            for lid in lot_ids
            for fn in (
                seasons.functions.lotApprovedGrams(lid),
                seasons.functions.lotClaimedGrams(lid),
            )
        ]
    )
    lot_approved = {lid: lot_reads[2 * i] for i, lid in enumerate(lot_ids)}
    lot_claimed = {lid: lot_reads[2 * i + 1] for i, lid in enumerate(lot_ids)}
    known_lots = [lid for lid in lot_ids if lid in lot_rows]
    lot_detail = at_all(
        [fn for lid in known_lots for fn in (harvest.functions.lotSpec(lid), lot_supply(lid))]
    )
    lot_spec = {lid: tuple(lot_detail[2 * i]) for i, lid in enumerate(known_lots)}
    lot_total = {lid: lot_detail[2 * i + 1] for i, lid in enumerate(known_lots)}
    for lot_id in lot_ids:
        lot = lot_rows.get(lot_id)
        record = Record("lots", {"lot_id": lot_id}, f"/lots/{lot_id}")
        lot_events: EventFilter = lambda lid=lot_id: lot_filter(s, lid)  # noqa: E731
        if lot is None:
            check("lot", f"lot {lot_id}", {"row": (None, "exists")}, record, lot_events)
            continue
        spec = lot_spec[lot_id]
        names = ("crop_id", "grade", "location_id", "harvest_week", "storage_class", "expiry_day")
        check(
            "lot",
            f"lot {lot_id}",
            {name: (getattr(lot, name), chain) for name, chain in zip(names, spec, strict=True)},
            record,
            lot_events,
        )
        check(
            "balance",
            f"lot {lot_id} amounts",
            {
                "total_supply": (lot.total_supply, lot_total[lot_id]),
                "approved_grams": (lot.approved_grams, lot_approved[lot_id]),
                "claimed_grams": (lot.claimed_grams, lot_claimed[lot_id]),
            },
            record,
            lot_events,
        )
    balances = {(r.lot_id, r.account): r.balance for r in s.scalars(select(LotBalance))}
    holders = set(balances)
    for a in events("CitrusHarvestToken", "TransferSingle", "TransferBatch"):
        ids = [a["id"]] if "id" in a else a["ids"]
        for lot_id in ids:
            for account in (a["from"], a["to"]):
                if account != ZERO_ADDRESS:
                    holders.add((int(lot_id), account))
    holder_list = sorted(holders)
    holder_chain = at_all([harvest.functions.balanceOf(cs(a), lid) for lid, a in holder_list])
    for (lot_id, account), chain in zip(holder_list, holder_chain, strict=True):
        check(
            "balance",
            f"lot {lot_id} balance {account}",
            {"balance": (balances.get((lot_id, account), 0), chain)},
            Record("lot_balances", {"lot_id": lot_id, "account": account}, f"/accounts/{account}/portfolio"),
            lambda lid=lot_id, a=account: and_(
                or_(
                    and_(_event("CitrusHarvestToken", "TransferSingle"), _has(id=lid)),
                    and_(_event("CitrusHarvestToken", "TransferBatch"), ARGS.contains({"ids": [str(lid)]})),
                ),
                or_(_has(**{"from": a}), _has(to=a)),
            ),
        )

    claimables = list(s.scalars(select(Claimable)))
    open_by_lot: dict[int, int] = {}
    claimable_chain = at_all([seasons.functions.claimable(r.lot_id, cs(r.account)) for r in claimables])
    for row, chain in zip(claimables, claimable_chain, strict=True):
        check(
            "balance",
            f"lot {row.lot_id} claimable {row.account}",
            {"claimable": (row.claimable, chain)},
            Record("claimables", {"lot_id": row.lot_id, "account": row.account}, f"/lots/{row.lot_id}"),
            lambda lid=row.lot_id: and_(
                _event("CitrusSeasonManager", "ReportApproved", "Claimed"), _has(lotId=lid)
            ),
        )
        open_by_lot[row.lot_id] = open_by_lot.get(row.lot_id, 0) + row.claimable
    for lot_id in lot_ids:
        # A missing claimable row shows up here: approved = still claimable + claimed.
        open_chain = lot_approved[lot_id] - lot_claimed[lot_id]
        check(
            "balance",
            f"lot {lot_id} open claimable total",
            {"open_claimable": (open_by_lot.get(lot_id, 0), open_chain)},
            Record("claimables", {"lot_id": lot_id}, f"/lots/{lot_id}"),
            lambda lid=lot_id: and_(
                _event("CitrusSeasonManager", "ReportApproved", "Claimed"), _has(lotId=lid)
            ),
        )

    # ---------------------------------------------------------------- seasons
    season_rows = {r.season_id: r for r in s.scalars(select(Season))}
    season_count = at(seasons.functions.seasonCount())
    check(
        "season",
        "season count",
        {"count": (len(season_rows), season_count)},
        Record("seasons", {}),
        lambda: _event("CitrusSeasonManager", "SeasonOpened"),
    )
    tree_seasons: dict[int, list[TreeSeason]] = {}
    for ts in s.scalars(select(TreeSeason)):
        tree_seasons.setdefault(ts.season_id, []).append(ts)
    capacity_rows = {(r.season_id, r.day): r.planned for r in s.scalars(select(SeasonDayCapacity))}
    planning = ("HarvestDayChosen", "HarvestDaySetByProducer")
    known_seasons = [sid for sid in range(1, season_count + 1) if sid in season_rows]
    season_chain = dict(
        zip(known_seasons, at_all([seasons.functions.getSeason(sid) for sid in known_seasons]), strict=True)
    )
    # Second round, now that each season's window is known: every tree season and window day.
    tree_season_keys = [(sid, ts.tree_id) for sid in known_seasons for ts in tree_seasons.get(sid, [])]
    day_keys = [
        (sid, day)
        for sid in known_seasons
        for day in range(season_chain[sid][0][4], season_chain[sid][0][5] + 1)
    ]
    n_keys = len(tree_season_keys)
    second = at_all(
        [seasons.functions.getTreeSeason(sid, t) for sid, t in tree_season_keys]
        + [seasons.functions.feePaid(sid, t) for sid, t in tree_season_keys]
        + [seasons.functions.feeDue(sid, t) for sid, t in tree_season_keys]
        + [seasons.functions.plannedOnDay(sid, day) for sid, day in day_keys]
    )
    tree_season_chain = dict(zip(tree_season_keys, second[:n_keys], strict=True))
    # Service fees (M11, ADR-0013): paid flag and what is still owed, per tree-season.
    fee_paid_chain = dict(zip(tree_season_keys, second[n_keys : 2 * n_keys], strict=True))
    fee_due_chain = dict(zip(tree_season_keys, second[2 * n_keys : 3 * n_keys], strict=True))
    planned_chain = dict(zip(day_keys, second[3 * n_keys :], strict=True))
    for season_id in range(1, season_count + 1):
        season = season_rows.get(season_id)
        record = Record("seasons", {"season_id": season_id}, f"/seasons/{season_id}")
        season_events: EventFilter = lambda sid=season_id: and_(  # noqa: E731
            _event("CitrusSeasonManager"), _has(seasonId=sid)
        )
        if season is None:
            check("season", f"season {season_id}", {"row": (None, "exists")}, record, season_events)
            continue
        (cfg, state_index, tree_count, snapshotted, planned, approved) = season_chain[season_id]
        agreement = s.get(ProducerAgreement, season_id)
        chain_cfg = (*cfg[:3], cfg[3].lower(), *cfg[4:10])
        cfg_names = (
            "crop_id",
            "marketing_year",
            "location_id",
            "producer",
            "window_start_day",
            "window_end_day",
            "plan_deadline_day",
            "daily_capacity",
            "shelf_life_days",
            "storage_class",
        )
        check(
            "season",
            f"season {season_id}",
            {
                "state": (season.state, SEASON_STATES[state_index]),
                **{
                    name: (getattr(season, name), chain)
                    for name, chain in zip(cfg_names, chain_cfg, strict=True)
                },
                "agreement_kind": (agreement.kind if agreement else None, AGREEMENT_KINDS[cfg[10][0]]),
                "beneficiary_share_bps": (agreement.beneficiary_share_bps if agreement else None, cfg[10][1]),
                "fixed_fee_wei": (int(agreement.fixed_fee_wei) if agreement else None, cfg[10][2]),
            },
            record,
            season_events,
        )
        check(
            "capacity",
            f"season {season_id} counters",
            {
                "tree_count": (season.tree_count, tree_count),
                "snapshotted": (season.snapshotted, snapshotted),
                "planned": (season.planned, planned),
                "approved": (season.approved, approved),
            },
            record,
            season_events,
        )
        rows = tree_seasons.get(season_id, [])
        check(
            "ownership",
            f"season {season_id} recorded trees",
            {"count": (len(rows), snapshotted)},
            Record("tree_seasons", {"season_id": season_id}, f"/seasons/{season_id}/trees"),
            lambda sid=season_id: and_(
                _event("CitrusSeasonManager", "BeneficiaryRecorded"), _has(seasonId=sid)
            ),
        )
        for ts in rows:
            beneficiary, harvest_day, is_planned, latest_report = tree_season_chain[(season_id, ts.tree_id)]
            ts_record = Record(
                "tree_seasons", {"season_id": season_id, "tree_id": ts.tree_id}, f"/trees/{ts.tree_id}"
            )
            check(
                "ownership",
                f"season {season_id} tree {ts.tree_id} beneficiary",
                {"beneficiary": (ts.beneficiary, beneficiary.lower())},
                ts_record,
                lambda sid=season_id, t=ts.tree_id: and_(
                    _event("CitrusSeasonManager", "BeneficiaryRecorded"), _has(seasonId=sid, treeId=t)
                ),
            )
            check(
                "capacity",
                f"season {season_id} tree {ts.tree_id} harvest day",
                {
                    "harvest_day": (ts.harvest_day if ts.planned else 0, harvest_day),
                    "planned": (ts.planned, is_planned),
                },
                ts_record,
                lambda sid=season_id, t=ts.tree_id: and_(
                    _event("CitrusSeasonManager", *planning), _has(seasonId=sid, treeId=t)
                ),
            )
            check(
                "season",
                f"season {season_id} tree {ts.tree_id} fee",
                {
                    "fee_paid": (ts.fee_payer is not None, fee_paid_chain[(season_id, ts.tree_id)]),
                    "fee_due": (
                        int(ts.fee_wei) if ts.fee_payer is None else 0,
                        fee_due_chain[(season_id, ts.tree_id)],
                    ),
                },
                ts_record,
                lambda sid=season_id, t=ts.tree_id: and_(
                    _event("CitrusSeasonManager", "BeneficiaryRecorded", "ServiceFeePaid"),
                    _has(seasonId=sid, treeId=t),
                ),
            )
            check(
                "report",
                f"season {season_id} tree {ts.tree_id} latest report",
                {"latest_report_id": (ts.latest_report_id or 0, latest_report)},
                ts_record,
                lambda sid=season_id, t=ts.tree_id: and_(
                    _event("CitrusSeasonManager", "ReportSubmitted"), _has(seasonId=sid, treeId=t)
                ),
            )
        for day in range(cfg[4], cfg[5] + 1):
            chain = planned_chain[(season_id, day)]
            check(
                "capacity",
                f"season {season_id} day {day} planned",
                {"planned": (capacity_rows.get((season_id, day), 0), chain)},
                Record(
                    "season_day_capacity",
                    {"season_id": season_id, "day": day},
                    f"/seasons/{season_id}/capacity",
                ),
                lambda sid=season_id, d=day: and_(
                    _event("CitrusSeasonManager", *planning),
                    _has(seasonId=sid),
                    or_(_has(day=d), _has(previousDay=d)),
                ),
            )

    # ---------------------------------------------------------------- reports
    report_rows = {r.report_id: r for r in s.scalars(select(HarvestReport))}
    report_count = at(seasons.functions.reportCount())
    check(
        "report",
        "report count",
        {"count": (len(report_rows), report_count)},
        Record("harvest_reports", {}),
        lambda: _event("CitrusSeasonManager", "ReportSubmitted"),
    )
    known_reports = [rid for rid in range(1, report_count + 1) if rid in report_rows]
    report_chain = dict(
        zip(known_reports, at_all([seasons.functions.getReport(rid) for rid in known_reports]), strict=True)
    )
    for report_id in range(1, report_count + 1):
        row = report_rows.get(report_id)
        record = Record("harvest_reports", {"report_id": report_id}, f"/reports/{report_id}")
        report_events: EventFilter = lambda r=report_id: and_(  # noqa: E731
            _event("CitrusSeasonManager"), _has(reportId=r)
        )
        if row is None:
            check("report", f"report {report_id}", {"row": (None, "exists")}, record, report_events)
            continue
        r = report_chain[report_id]
        check(
            "report",
            f"report {report_id}",
            {
                "season_id": (row.season_id, r[0]),
                "tree_id": (row.tree_id, r[1]),
                "grams": (row.grams, r[2]),
                "grade": (row.grade, r[3]),
                "submitter": (row.submitter, r[5].lower()),
                "auditor": (row.auditor or ZERO_ADDRESS, r[6].lower()),
                "status": (row.status, REPORT_STATUSES[r[7]]),
                "lot_id": (row.lot_id or 0, r[8]),
            },
            record,
            report_events,
        )
        # ADR-0013: an approved report forfeited its share exactly when the tree's fee is still due
        # (approval happens while Harvesting, when the fee can no longer be paid).
        due = fee_due_chain.get((r[0], r[1]))
        if REPORT_STATUSES[r[7]] == "Approved" and due is not None:
            check(
                "report",
                f"report {report_id} forfeit",
                {"forfeited": (row.forfeited_grams is not None, due > 0)},
                record,
                lambda rid=report_id: and_(
                    _event("CitrusSeasonManager", "ReportApproved", "ShareForfeited"), _has(reportId=rid)
                ),
            )

    # ---------------------------------------------------------------- market
    listing_rows = {r.listing_id: r for r in s.scalars(select(Listing))}
    listing_count = at(market.functions.listingCount())
    check(
        "listing",
        "listing count",
        {"count": (len(listing_rows), listing_count)},
        Record("listings", {}),
        lambda: _event("CitrusMarketplace", "Listed"),
    )
    known_listings = [lid for lid in range(1, listing_count + 1) if lid in listing_rows]
    listing_chain = dict(
        zip(known_listings, at_all([market.functions.getListing(lid) for lid in known_listings]), strict=True)
    )
    for listing_id in range(1, listing_count + 1):
        listing = listing_rows.get(listing_id)
        record = Record("listings", {"listing_id": listing_id}, f"/listings/{listing_id}")
        listing_events: EventFilter = lambda lid=listing_id: and_(  # noqa: E731
            _event("CitrusMarketplace"), _has(listingId=lid)
        )
        if listing is None:
            check("listing", f"listing {listing_id}", {"row": (None, "exists")}, record, listing_events)
            continue
        (seller, asset_type, token_id, remaining, price, active, valid_until, epoch, transfers) = (
            listing_chain[listing_id]
        )
        check(
            "listing",
            f"listing {listing_id}",
            {
                "seller": (listing.seller, seller.lower()),
                "asset_type": (listing.asset_type, ASSET_TYPES[asset_type]),
                "token_id": (listing.token_id, token_id),
                "remaining": (listing.remaining, remaining),
                "price_per_unit": (int(listing.price_per_unit), price),
                "active": (listing.active, active),
                "valid_until_day": (listing.valid_until_day, valid_until),
                "epoch": (listing.epoch, epoch),
                "tree_transfers": (listing.tree_transfers, transfers),
            },
            record,
            listing_events,
        )
    epochs = {r.seller: r.epoch for r in s.scalars(select(SellerEpoch))}
    sellers = set(epochs) | {a["seller"] for a in events("CitrusMarketplace", "SellerEpochIncremented")}
    seller_list = sorted(sellers)
    epoch_chain = at_all([market.functions.sellerEpoch(cs(a)) for a in seller_list])
    for seller, chain_epoch in zip(seller_list, epoch_chain, strict=True):
        check(
            "authority",
            f"seller epoch {seller}",
            {"epoch": (epochs.get(seller, 0), chain_epoch)},
            Record("seller_epochs", {"seller": seller}, f"/listings?seller={seller}"),
            lambda a=seller: and_(_event("CitrusMarketplace", "SellerEpochIncremented"), _has(seller=a)),
        )

    # SIM allowances (M7.4): set by Approval, spent by the marketplace and the exchange.
    allowances = {(r.owner, r.spender): int(r.amount) for r in s.scalars(select(SimAllowance))}
    pairs = set(allowances) | {(a["owner"], a["spender"]) for a in events("MockSIM", "Approval")}
    pairs |= {(a["buyer"], market.address.lower()) for a in events("CitrusMarketplace", "Purchased")}
    pairs |= {(a["buyer"], spot.address.lower()) for a in events("CitrusSpotSettlement", "Settled")}
    pair_list = sorted(pairs)
    allowance_chain = at_all([sim.functions.allowance(cs(o), cs(sp)) for o, sp in pair_list])
    for (owner, spender), chain_allowance in zip(pair_list, allowance_chain, strict=True):
        check(
            "authority",
            f"SIM allowance {owner} -> {spender}",
            {"amount": (allowances.get((owner, spender), 0), chain_allowance)},
            Record("sim_allowances", {"owner": owner, "spender": spender}),
            lambda o=owner, sp=spender: and_(_event("MockSIM", "Approval"), _has(owner=o, spender=sp)),
        )

    # ---------------------------------------------------------------- Hal and feed
    products = {(r.crop_id, r.grade): r for r in s.scalars(select(HalProduct))}
    product_events = events("HalBuyer", "ProductConfigured", "ReferenceSynced")
    keys = set(products) | {(int(a["cropId"]), int(a["grade"])) for a in product_events}
    product_keys = sorted(keys)
    product_chain = at_all([hal.functions.product(c, g) for c, g in product_keys])
    for (crop_id, grade), (ref, limit, slope) in zip(product_keys, product_chain, strict=True):
        product = products.get((crop_id, grade))
        check(
            "hal",
            f"hal product {crop_id}/{grade}",
            {
                "ref_price_per_gram": (int(product.ref_price_per_gram) if product else None, ref),
                "daily_limit_grams": (product.daily_limit_grams if product else None, limit),
                "slope_bps": (product.slope_bps if product else None, slope),
            },
            Record("hal_products", {"crop_id": crop_id, "grade": grade}, "/hal/products"),
            lambda c=crop_id, g=grade: and_(
                _event("HalBuyer", "ProductConfigured", "ReferenceSynced"), _has(cropId=c, grade=g)
            ),
        )
    fills = {(r.day, r.crop_id, r.grade): r.grams for r in s.scalars(select(HalDailyFill))}
    fill_keys = set(fills) | {
        (int(a["day"]), int(a["cropId"]), int(a["grade"])) for a in events("HalBuyer", "HalPurchase")
    }
    fill_list = sorted(fill_keys)
    bought_chain = at_all([hal.functions.boughtOn(d, c, g) for d, c, g in fill_list])
    for (day, crop_id, grade), bought in zip(fill_list, bought_chain, strict=True):
        check(
            "capacity",
            f"hal day {day} {crop_id}/{grade}",
            {"bought_grams": (fills.get((day, crop_id, grade), 0), bought)},
            Record("hal_daily_fills", {"day": day, "crop_id": crop_id, "grade": grade}, "/hal/purchases"),
            lambda d=day, c=crop_id, g=grade: and_(
                _event("HalBuyer", "HalPurchase"), _has(day=d, cropId=c, grade=g)
            ),
        )

    cfg_row = s.get(OracleConfig, 1)
    check(
        "authority",
        "oracle config",
        {
            "hal_feed": (cfg_row.hal_feed if cfg_row else None, at(hal.functions.priceFeed()).lower()),
            "heartbeat_days": (
                cfg_row.heartbeat_days if cfg_row else None,
                at(feed.functions.heartbeatDays()),
            ),
            "max_deviation_bps": (
                cfg_row.max_deviation_bps if cfg_row else None,
                at(feed.functions.maxDeviationBps()),
            ),
        },
        Record("oracle_config", {"id": 1}, "/feed/latest"),
        lambda: or_(_event("HalBuyer", "PriceFeedSet"), _event("CitrusPriceFeed", "FeedConfigUpdated")),
    )
    latest_rows = {(r.crop_id, r.grade): r for r in s.scalars(select(PriceFeedLatest))}
    feed_keys = set(latest_rows) | {
        (int(a["cropId"]), int(a["grade"])) for a in events("CitrusPriceFeed", "PriceReported")
    }
    feed_list = sorted(feed_keys)
    latest_chain = at_all([feed.functions.latest(c, g) for c, g in feed_list])
    for (crop_id, grade), (price, day, source_hash) in zip(feed_list, latest_chain, strict=True):
        row = latest_rows.get((crop_id, grade))
        check(
            "feed",
            f"feed {crop_id}/{grade}",
            {
                "price_per_gram": (int(row.price_per_gram) if row else None, price),
                "day": (row.day if row else None, day),
                "source_hash": (row.source_hash if row else None, "0x" + bytes(source_hash).hex()),
            },
            Record("price_feed_latest", {"crop_id": crop_id, "grade": grade}, "/feed/latest"),
            lambda c=crop_id, g=grade: and_(
                _event("CitrusPriceFeed", "PriceReported"), _has(cropId=c, grade=g)
            ),
        )

    # ---------------------------------------------------------------- spot exchange (M7.2)
    # Orders live off chain; the chain knows them by hash. The hashes come from the projection and
    # from every event that names one, so a fill or cancel the projection missed still shows up.
    order_rows = {r.order_hash: r for r in s.scalars(select(SpotOrderState))}
    order_hashes = set(order_rows)
    for a in events("CitrusSpotSettlement", "Settled"):
        order_hashes |= {a["makerHash"], a["takerHash"]}
    order_hashes |= {a["orderHash"] for a in events("CitrusSpotSettlement", "OrderCancelled")}
    order_list = sorted(order_hashes)
    filled_chain = at_all([spot.functions.filled(h) for h in order_list])
    cancelled_chain = at_all([spot.functions.cancelled(h) for h in order_list])
    for order_hash, chain_filled, chain_cancelled in zip(
        order_list, filled_chain, cancelled_chain, strict=True
    ):
        order = order_rows.get(order_hash)
        check(
            "spot",
            f"spot order {order_hash}",
            {
                "filled": (order.filled if order else 0, chain_filled),
                "cancelled": (order.cancelled if order else False, chain_cancelled),
            },
            Record("spot_order_states", {"order_hash": order_hash}),
            lambda h=order_hash: or_(
                and_(_event("CitrusSpotSettlement", "Settled"), _has(makerHash=h)),
                and_(_event("CitrusSpotSettlement", "Settled"), _has(takerHash=h)),
                and_(_event("CitrusSpotSettlement", "OrderCancelled"), _has(orderHash=h)),
            ),
        )
    spot_epochs = {r.trader: r.epoch for r in s.scalars(select(SpotEpoch))}
    epoch_events = events("CitrusSpotSettlement", "EpochIncremented")
    traders = sorted(set(spot_epochs) | {a["trader"] for a in epoch_events})
    spot_epoch_chain = at_all([spot.functions.epoch(cs(t)) for t in traders])
    for trader, chain_epoch in zip(traders, spot_epoch_chain, strict=True):
        check(
            "spot",
            f"spot epoch {trader}",
            {"epoch": (spot_epochs.get(trader, 0), chain_epoch)},
            Record("spot_epochs", {"trader": trader}),
            lambda t=trader: and_(_event("CitrusSpotSettlement", "EpochIncremented"), _has(trader=t)),
        )

    fee = s.get(SpotFee, 1)
    (chain_fee,) = at_all([spot.functions.feeBps()])
    check(
        "spot",
        "spot fee",
        {"fee_bps": (fee.fee_bps if fee else None, chain_fee)},
        Record("spot_fee", {"id": 1}),
        lambda: _event("CitrusSpotSettlement", "FeeSet"),
    )

    if report.differences:
        report.status = "differences"
    return report


def format_text(report: VerifyReport) -> list[str]:
    """Terminal form of a report: where it was checked, each difference with its row and last
    event, then checks and differences per group. ASCII only: Windows consoles
    may use a legacy code page."""
    head = f"chain {report.chain_id}"
    if report.deployment_id:
        head += f" | deployment {report.deployment_id}"
    if report.block is not None:
        head += f" | block {report.block} ({report.block_hash})"
    out = [head]
    if report.status == "not_comparable":
        return [*out, f"not comparable: {report.reason}"]
    for d in report.differences:
        out.append(d.line())
        if d.record is not None:
            key = ", ".join(f"{k}={v}" for k, v in d.record.key.items())
            out.append(
                f"    row: {d.record.table}({key})" + (f" | api {d.record.api}" if d.record.api else "")
            )
        if d.last_event is not None:
            e = d.last_event
            out.append(
                f"    last event: block {e.block_number} log {e.log_index} "
                f"{e.contract}.{e.event} tx {e.tx_hash}"
            )
        elif d.record is not None:
            out.append("    last event: none stored")
    width = max(len(g) for g in report.groups)
    for name, g in report.groups.items():
        if g.checked:
            mark = "DIFF" if g.differences else "ok  "
            out.append(f"{mark} {name:<{width}} {g.checked:>6} checked {g.differences:>4} different")
    out.append(f"{report.checked} checks, {len(report.differences)} difference(s)")
    return out
