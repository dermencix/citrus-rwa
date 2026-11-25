// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {Vm} from "forge-std/Vm.sol";
import {CitrusTestBase} from "../utils/CitrusTestBase.sol";
import {SimClock} from "../../src/SimClock.sol";
import {CitrusHarvestToken} from "../../src/CitrusHarvestToken.sol";
import {CitrusSeasonManager} from "../../src/CitrusSeasonManager.sol";

/// @notice Random sequences over one season: plan, re-plan, batch swaps and rotations, producer
///         defaults, clock moves, start of harvest, service fee payments (M11), reports, approvals and
///         rejections, single and batch claims. Inputs are biased toward valid calls; reverts are allowed
///         (fail_on_revert = false), so the handler never asserts: it counts what it sees in ghost
///         variables and the invariants check them.
contract PlanningHandler is Test {
    SimClock internal clock;
    CitrusHarvestToken internal harvest;
    CitrusSeasonManager internal seasons;
    uint256 internal seasonId;
    address internal admin;
    address internal producer;
    address internal auditor;
    address[] internal owners;
    mapping(address owner => uint256[] trees) internal treesOf;
    uint256 public treeCount;

    // Ghost counters, to show the sequences really happen.
    uint256 public batchPlans;
    uint256 public swaps;
    uint256 public approvals;
    uint256 public claims;
    uint256 public payments;
    uint256 public forfeits;

    // Ghosts of the service fees and the split (M11, §8.5 #31-#34).
    uint16 internal shareBps;
    uint256 internal fee;
    uint32 internal deadline;
    mapping(uint256 treeId => uint256 events) public paidEvents;
    uint256 public paidAmountBad; // a ServiceFeePaid with another amount or producer
    uint256 public windowViolations; // a payment outside Locked / after the deadline / for the producer's tree
    mapping(address payer => uint256 wei_) public spent;
    uint256 public received; // by the producer
    uint256 public forfeitMismatch; // ShareForfeited without a fee due, or the other way round
    mapping(address account => uint256 grams) public credited; // independent split of every approval

    constructor(
        SimClock clock_,
        CitrusHarvestToken harvest_,
        CitrusSeasonManager seasons_,
        uint256 seasonId_,
        address[3] memory roles, // admin, producer, auditor
        address[] memory owners_,
        uint256[] memory treeOwner // treeOwner[t - 1] = index into owners_
    ) {
        clock = clock_;
        harvest = harvest_;
        seasons = seasons_;
        seasonId = seasonId_;
        (admin, producer, auditor) = (roles[0], roles[1], roles[2]);
        owners = owners_;
        treeCount = treeOwner.length;
        for (uint256 t = 0; t < treeOwner.length; ++t) {
            treesOf[owners_[treeOwner[t]]].push(t + 1);
        }
        CitrusSeasonManager.SeasonConfig memory cfg = seasons_.getSeason(seasonId_).config;
        (shareBps, fee, deadline) =
        (cfg.agreement.beneficiaryShareBps, cfg.agreement.fixedFeeWei, cfg.planDeadlineDay);
    }

    function _owner(uint256 seed) internal view returns (address) {
        return owners[seed % owners.length];
    }

    function _day(uint256 seed) internal pure returns (uint32) {
        return uint32(88 + seed % 16); // mostly inside the window 90..100, sometimes outside
    }

    /// @dev Ascending subset of the owner's trees chosen by the bits of `mask` (at least one tree).
    function _subset(address owner, uint256 mask) internal view returns (uint256[] memory ids) {
        uint256[] storage all = treesOf[owner];
        uint256 n;
        for (uint256 i = 0; i < all.length; ++i) {
            if (mask >> i & 1 == 1) n++;
        }
        if (n == 0) {
            ids = new uint256[](1);
            ids[0] = all[mask % all.length];
            return ids;
        }
        ids = new uint256[](n);
        uint256 k;
        for (uint256 i = 0; i < all.length; ++i) {
            if (mask >> i & 1 == 1) ids[k++] = all[i];
        }
    }

    function _days(uint256[] memory ids, uint256 seed) internal view returns (uint32[] memory harvestDays) {
        harvestDays = new uint32[](ids.length);
        // One in three batches rotates the trees' current days (a swap when two trees are chosen):
        // only possible as a batch when those days are full.
        bool rotate = seed % 3 == 0 && ids.length > 1;
        for (uint256 i = 0; i < ids.length; ++i) {
            if (rotate) {
                harvestDays[i] = seasons.getTreeSeason(seasonId, ids[(i + 1) % ids.length]).harvestDay;
            } else {
                harvestDays[i] = _day(uint256(keccak256(abi.encode(seed, i))));
            }
        }
    }

    // ---------------------------------------------------------------- planning

    function choose(uint256 ownerSeed, uint256 treeSeed, uint256 daySeed) external {
        address owner = _owner(ownerSeed);
        uint256[] storage mine = treesOf[owner];
        vm.prank(owner);
        seasons.chooseHarvestDay(seasonId, mine[treeSeed % mine.length], _day(daySeed));
    }

    function chooseBatch(uint256 ownerSeed, uint256 mask, uint256 daySeed) external {
        address owner = _owner(ownerSeed);
        uint256[] memory ids = _subset(owner, mask);
        uint32[] memory harvestDays = _days(ids, daySeed);
        vm.prank(owner);
        seasons.chooseHarvestDays(seasonId, ids, harvestDays);
        batchPlans++;
        if (daySeed % 3 == 0 && ids.length > 1) swaps++;
    }

    function producerSet(uint256 treeSeed, uint256 daySeed) external {
        vm.prank(producer);
        seasons.producerSetHarvestDay(seasonId, 1 + treeSeed % treeCount, _day(daySeed));
    }

    function producerBatch(uint256 ownerSeed, uint256 mask, uint256 daySeed) external {
        uint256[] memory ids = _subset(_owner(ownerSeed), mask);
        uint32[] memory harvestDays = _days(ids, daySeed);
        vm.prank(producer);
        seasons.producerSetHarvestDays(seasonId, ids, harvestDays);
        batchPlans++;
    }

    /// @dev Small steps, or jumps to the next phase: past the plan deadline (80) or into the window.
    function advance(uint256 seed) external {
        uint32 today = clock.today();
        if (today >= 130) return;
        uint32 to;
        uint256 mode = seed % 4;
        if (mode == 0) to = today + 1 + uint32(seed % 3);
        else if (mode == 1) to = today < 81 ? 81 : today + 1;
        else if (mode == 2) to = today < 100 ? uint32(90 + seed % 11) : today + 1;
        else to = today + 1 + uint32(seed % 12);
        if (to <= today) to = today + 1;
        vm.prank(admin);
        clock.advanceTo(to);
    }

    /// @dev The producer's default days for every unplanned tree: first day from today with room.
    function assignDefaults() external {
        uint32 from = clock.today() < 90 ? 90 : clock.today();
        uint256 n;
        for (uint256 t = 1; t <= treeCount; ++t) {
            if (!seasons.getTreeSeason(seasonId, t).planned) n++;
        }
        if (n == 0) return;
        uint256[] memory ids = new uint256[](n);
        uint32[] memory harvestDays = new uint32[](n);
        uint16 capacity = seasons.getSeason(seasonId).config.dailyCapacity;
        uint32 day = from;
        uint256 used = day <= 100 ? seasons.plannedOnDay(seasonId, day) : 0;
        uint256 k;
        for (uint256 t = 1; t <= treeCount; ++t) {
            if (seasons.getTreeSeason(seasonId, t).planned) continue;
            while (day <= 100 && used >= capacity) {
                day++;
                used = day <= 100 ? seasons.plannedOnDay(seasonId, day) : 0;
            }
            ids[k] = t;
            harvestDays[k++] = day; // past 100 the call reverts: the window has no room left
            used++;
        }
        vm.prank(producer);
        seasons.producerSetHarvestDays(seasonId, ids, harvestDays);
        batchPlans++;
    }

    function startHarvest() external {
        vm.prank(admin);
        seasons.startHarvest(seasonId);
    }

    // ---------------------------------------------------------------- service fees

    /// @dev Some of an owner's trees (mostly the unpaid ones), paid by the owner or sometimes by another.
    function payFees(uint256 payerSeed, uint256 ownerSeed, uint256 mask) external {
        address owner = _owner(ownerSeed);
        uint256[] memory ids = _subset(owner, mask);
        if (payerSeed % 3 != 0) {
            uint256 n;
            for (uint256 i = 0; i < ids.length; ++i) {
                if (!seasons.feePaid(seasonId, ids[i])) ids[n++] = ids[i];
            }
            if (n == 0) return;
            assembly ("memory-safe") {
                mstore(ids, n)
            }
        }
        address payer = payerSeed % 4 == 1 ? owners[(ownerSeed + 1) % owners.length] : owner;
        bool locked = seasons.getSeason(seasonId).state == CitrusSeasonManager.SeasonState.Locked;
        bool beforeDeadline = clock.today() <= deadline;

        vm.recordLogs();
        vm.prank(payer);
        try seasons.payServiceFees(seasonId, ids) {}
        catch {
            vm.getRecordedLogs();
            return;
        }
        Vm.Log[] memory logs = vm.getRecordedLogs();
        payments++;
        for (uint256 i = 0; i < logs.length; ++i) {
            if (
                logs[i].emitter != address(seasons)
                    || logs[i].topics[0] != CitrusSeasonManager.ServiceFeePaid.selector
            ) continue;
            uint256 treeId = uint256(logs[i].topics[2]);
            (address to, uint256 amount) = abi.decode(logs[i].data, (address, uint256));
            paidEvents[treeId]++;
            if (amount != fee || to != producer) paidAmountBad++;
            bool producersTree = seasons.getTreeSeason(seasonId, treeId).beneficiary == producer;
            if (!locked || !beforeDeadline || producersTree) windowViolations++;
            spent[payer] += amount;
            received += amount;
        }
    }

    // ---------------------------------------------------------------- reports and claims

    /// @dev Reports a tree whose day has come and that has no open report (any tree if none fits).
    function submit(uint256 treeSeed, uint64 grams, uint8 gradeSeed) external {
        uint256 tree = 1 + treeSeed % treeCount;
        for (uint256 i = 0; i < treeCount; ++i) {
            uint256 t = 1 + (treeSeed + i) % treeCount;
            CitrusSeasonManager.TreeSeason memory ts = seasons.getTreeSeason(seasonId, t);
            CitrusSeasonManager.ReportStatus status = ts.latestReportId == 0
                ? CitrusSeasonManager.ReportStatus.None
                : seasons.getReport(ts.latestReportId).status;
            bool open = status == CitrusSeasonManager.ReportStatus.Pending
                || status == CitrusSeasonManager.ReportStatus.Approved;
            if (ts.planned && ts.harvestDay <= clock.today() && !open) {
                tree = t;
                break;
            }
        }
        vm.prank(producer);
        seasons.submitReport(
            seasonId,
            tree,
            uint64(bound(grams, 1, 200_000)),
            uint8(1 + gradeSeed % 3),
            keccak256(abi.encode(treeSeed, grams))
        );
    }

    /// @dev Approves or rejects a pending report (the latest one if none is pending).
    function review(uint256 reportSeed, bool approve) external {
        uint256 count = seasons.reportCount();
        if (count == 0) return;
        uint256 reportId = count;
        for (uint256 i = 0; i < count; ++i) {
            uint256 r = 1 + (reportSeed + i) % count;
            if (seasons.getReport(r).status == CitrusSeasonManager.ReportStatus.Pending) {
                reportId = r;
                break;
            }
        }
        if (!approve) {
            vm.prank(auditor);
            seasons.rejectReport(reportId, bytes32("reason"));
            return;
        }
        CitrusSeasonManager.HarvestReport memory rep = seasons.getReport(reportId);
        address beneficiary = seasons.getTreeSeason(seasonId, rep.treeId).beneficiary;
        bool wasDue = seasons.feeDue(seasonId, rep.treeId) > 0;

        vm.recordLogs();
        vm.prank(auditor);
        try seasons.approveReport(reportId) {}
        catch {
            vm.getRecordedLogs();
            return;
        }
        Vm.Log[] memory logs = vm.getRecordedLogs();
        approvals++;

        // The split computed here, independently of splitHarvest.
        uint256 share = uint256(rep.grams) * shareBps / 10_000;
        uint256 seen;
        for (uint256 i = 0; i < logs.length; ++i) {
            if (
                logs[i].emitter != address(seasons)
                    || logs[i].topics[0] != CitrusSeasonManager.ShareForfeited.selector
            ) continue;
            seen++;
            (address who, uint256 grams) = abi.decode(logs[i].data, (address, uint256));
            if (who != beneficiary || grams != share) forfeitMismatch++;
        }
        if (seen != (wasDue ? 1 : 0)) forfeitMismatch++;
        if (wasDue) {
            forfeits++;
            credited[producer] += rep.grams;
        } else {
            credited[beneficiary] += share;
            credited[producer] += rep.grams - share;
        }
    }

    function claim(uint256 ownerSeed, uint256 lotSeed) external {
        uint256 lots = harvest.lotCount();
        if (lots == 0) return;
        address owner = _owner(ownerSeed);
        vm.prank(owner);
        seasons.claim(1 + lotSeed % lots, owner);
        claims++;
    }

    function claimBatch(uint256 ownerSeed, uint256 mask) external {
        uint256 lots = harvest.lotCount();
        if (lots == 0) return;
        address owner = _owner(ownerSeed);
        uint256 n;
        for (uint256 i = 1; i <= lots; ++i) {
            if (mask >> i & 1 == 1 && seasons.claimable(i, owner) > 0) n++;
        }
        if (n == 0) return;
        uint256[] memory ids = new uint256[](n);
        uint256 k;
        for (uint256 i = 1; i <= lots; ++i) {
            if (mask >> i & 1 == 1 && seasons.claimable(i, owner) > 0) ids[k++] = i;
        }
        vm.prank(owner);
        seasons.claimBatch(ids, owner);
        claims++;
    }
}

contract PlanningInvariantTest is CitrusTestBase {
    PlanningHandler internal handler;
    uint256 internal seasonId;
    uint16 internal constant CAPACITY = 2;
    uint32 internal constant FIRST = 90;
    uint32 internal constant LAST = 100;
    uint256 internal constant TREES = 12;
    address[] internal owners;
    address[] internal accounts; // everyone who can hold a share or pay a fee
    mapping(address account => uint256 sim) internal initialSim;

    /// @dev The season's agreement; the fee variant below overrides it.
    function _agreement() internal view virtual returns (CitrusSeasonManager.ProducerAgreement memory) {
        return _seasonConfig(WASHINGTON).agreement;
    }

    function _owners() internal view virtual returns (address[] memory list) {
        list = new address[](3);
        (list[0], list[1], list[2]) = (ayse, mehmet, buyer);
    }

    function setUp() public override {
        super.setUp();
        owners = _owners();
        uint256[] memory treeOwner = new uint256[](TREES);
        uint256[] memory ids = new uint256[](TREES);
        for (uint256 t = 0; t < TREES; ++t) {
            treeOwner[t] = t % owners.length;
            ids[t] = t + 1;
            _mintTree(owners[t % owners.length], t + 1, WASHINGTON);
        }
        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(WASHINGTON);
        (cfg.windowStartDay, cfg.windowEndDay, cfg.dailyCapacity, cfg.shelfLifeDays) =
        (FIRST, LAST, CAPACITY, 1_000);
        cfg.agreement = _agreement();
        vm.prank(admin);
        seasonId = seasons.openSeason(cfg);
        _snapshot(seasonId, ids);
        accounts = [ayse, mehmet, buyer, producer];
        for (uint256 a = 0; a < accounts.length; ++a) {
            _approveSimForFees(accounts[a]);
            initialSim[accounts[a]] = sim.balanceOf(accounts[a]);
        }

        handler = new PlanningHandler(
            clock, harvest, seasons, seasonId, [admin, producer, auditor], owners, treeOwner
        );
        targetContract(address(handler));
    }

    /// §8.5 #9: no day holds more trees than its capacity.
    function invariant_DayCapacityHolds() public view {
        for (uint32 d = FIRST; d <= LAST; ++d) {
            assertLe(seasons.plannedOnDay(seasonId, d), CAPACITY);
        }
    }

    /// The per-day counters, the season counter and the trees' own days always agree.
    function invariant_PlanCountersMatchTheTrees() public view {
        uint256[LAST - FIRST + 1] memory perDay;
        uint256 planned;
        for (uint256 t = 1; t <= TREES; ++t) {
            CitrusSeasonManager.TreeSeason memory ts = seasons.getTreeSeason(seasonId, t);
            if (!ts.planned) continue;
            planned++;
            assertGe(ts.harvestDay, FIRST);
            assertLe(ts.harvestDay, LAST);
            perDay[ts.harvestDay - FIRST]++;
        }
        assertEq(seasons.getSeason(seasonId).planned, planned);
        for (uint32 d = FIRST; d <= LAST; ++d) {
            assertEq(seasons.plannedOnDay(seasonId, d), perDay[d - FIRST]);
        }
    }

    /// §8.5 #2: the snapshot beneficiaries never change, whatever is planned or claimed.
    function invariant_RightsStayWithTheSnapshot() public view {
        for (uint256 t = 1; t <= TREES; ++t) {
            assertEq(seasons.getTreeSeason(seasonId, t).beneficiary, owners[(t - 1) % owners.length]);
        }
    }

    /// §8.5 #4-7: one approved report per tree; approved grams equal what the lots hold as shares,
    /// and every claimed gram is a minted token.
    function invariant_GramsAreConserved() public view {
        uint256 approvedReports;
        uint256 approvedGrams;
        bool[TREES + 1] memory seen;
        for (uint256 r = 1; r <= seasons.reportCount(); ++r) {
            CitrusSeasonManager.HarvestReport memory rep = seasons.getReport(r);
            if (rep.status != CitrusSeasonManager.ReportStatus.Approved) continue;
            assertFalse(seen[rep.treeId], "two approved reports for one tree");
            seen[rep.treeId] = true;
            approvedReports++;
            approvedGrams += rep.grams;
        }
        assertEq(seasons.getSeason(seasonId).approved, approvedReports);

        uint256 lotGrams;
        for (uint256 lot = 1; lot <= harvest.lotCount(); ++lot) {
            uint256 open;
            for (uint256 a = 0; a < accounts.length; ++a) {
                open += seasons.claimable(lot, accounts[a]);
            }
            assertEq(seasons.lotApprovedGrams(lot), open + seasons.lotClaimedGrams(lot));
            assertEq(harvest.totalSupply(lot), seasons.lotClaimedGrams(lot));
            lotGrams += seasons.lotApprovedGrams(lot);
        }
        assertEq(lotGrams, approvedGrams);
    }

    /// §8.5 #31: a tree-season's fee is paid at most once, always the season's fee to its producer.
    function invariant_FeePaidOnceAtTheSeasonFee() public view {
        for (uint256 t = 1; t <= TREES; ++t) {
            assertEq(handler.paidEvents(t), seasons.feePaid(seasonId, t) ? 1 : 0);
        }
        assertEq(handler.paidAmountBad(), 0);
    }

    /// §8.5 #32: fees are paid only while Locked, until the plan deadline, never for the producer's tree.
    function invariant_FeesOnlyInTheWindow() public view {
        assertEq(handler.windowViolations(), 0);
    }

    /// §8.5 #33: what payers lose the producer gains; the season manager holds no SIM.
    function invariant_FeesConserveSim() public view {
        assertEq(sim.balanceOf(address(seasons)), 0);
        uint256 totalSpent;
        for (uint256 a = 0; a < accounts.length; ++a) {
            address account = accounts[a];
            uint256 gained = account == producer ? handler.received() : 0;
            assertEq(sim.balanceOf(account), initialSim[account] + gained - handler.spent(account));
            totalSpent += handler.spent(account);
        }
        assertEq(totalSpent, handler.received());
    }

    /// §8.5 #34 (and #5): every account holds (claimable + claimed) exactly the split computed
    /// independently for each approval: an unpaid tree's whole harvest goes to the producer.
    function invariant_SplitAndForfeitsMatch() public view {
        assertEq(handler.forfeitMismatch(), 0);
        for (uint256 a = 0; a < accounts.length; ++a) {
            uint256 held;
            for (uint256 lot = 1; lot <= harvest.lotCount(); ++lot) {
                held += seasons.claimable(lot, accounts[a]) + harvest.balanceOf(accounts[a], lot);
            }
            assertEq(held, handler.credited(accounts[a]));
        }
    }
}

/// @notice The same sequences in a hybrid season (fee + 70% share, M11). The producer owns some
///         trees too, so the "no fee for the producer's own tree" branch runs.
contract FeePlanningInvariantTest is PlanningInvariantTest {
    function _agreement() internal pure override returns (CitrusSeasonManager.ProducerAgreement memory) {
        return CitrusSeasonManager.ProducerAgreement({
            kind: CitrusSeasonManager.AgreementKind.Hybrid, beneficiaryShareBps: 7_000, fixedFeeWei: FEE
        });
    }

    function _owners() internal view override returns (address[] memory list) {
        list = new address[](4);
        (list[0], list[1], list[2], list[3]) = (ayse, mehmet, buyer, producer);
    }
}
