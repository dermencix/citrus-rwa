// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {CitrusTestBase} from "./utils/CitrusTestBase.sol";
import {CitrusSeasonManager} from "../src/CitrusSeasonManager.sol";

/// @notice Single and batch paths must agree (ADR-0011). From the same random starting plan and the
///         same random target plan, applying the moves one by one (in an order where every step finds
///         room) and as one batch end in the same state. When no such order exists (a cycle through
///         full days: a swap or rotation) only the batch can do it, and it must land exactly on the
///         target. A batch reverts exactly when some single step of it would be refused.
contract BatchEquivalenceTest is CitrusTestBase {
    uint256 internal constant N = 6; // Ayse's trees 1..6
    uint32 internal constant FIRST = 90;
    uint32 internal constant DAYS = 4; // window 90..93
    uint16 internal constant CAPACITY = 2; // 8 slots for 6 trees: full days are common

    uint256 internal seasonId;
    uint256 public cycles; // how often the batch did what no single order could

    function setUp() public override {
        super.setUp();
        uint256[] memory ids = new uint256[](N + 1);
        for (uint256 t = 1; t <= N; ++t) {
            ids[t - 1] = t;
            _mintTree(ayse, t, WASHINGTON);
        }
        ids[N] = N + 1;
        _mintTree(mehmet, N + 1, WASHINGTON); // someone else's tree in the same season
        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(WASHINGTON);
        (cfg.windowStartDay, cfg.windowEndDay, cfg.dailyCapacity, cfg.shelfLifeDays) =
        (FIRST, FIRST + DAYS - 1, CAPACITY, 1_000);
        vm.prank(admin);
        seasonId = seasons.openSeason(cfg);
        _snapshot(seasonId, ids);
    }

    // ---------------------------------------------------------------------
    // Helpers
    // ---------------------------------------------------------------------

    /// @dev A random plan within capacity: each tree gets a free slot, or stays unplanned (day 0).
    function _randomPlan(uint256 seed, bool allowUnplanned) internal pure returns (uint32[N] memory plan) {
        uint256[DAYS] memory used;
        for (uint256 t = 0; t < N; ++t) {
            uint256 r = uint256(keccak256(abi.encode(seed, t)));
            if (allowUnplanned && r % 4 == 0) continue;
            for (uint256 k = 0; k < DAYS; ++k) {
                uint256 d = (r / 4 + k) % DAYS;
                if (used[d] < CAPACITY) {
                    used[d]++;
                    plan[t] = FIRST + uint32(d);
                    break;
                }
            }
        }
    }

    function _applyStart(uint32[N] memory start) internal {
        for (uint256 t = 0; t < N; ++t) {
            if (start[t] != 0) {
                vm.prank(ayse);
                seasons.chooseHarvestDay(seasonId, t + 1, start[t]);
            }
        }
    }

    /// @dev Moves that change something, in tree order.
    function _moves(uint32[N] memory start, uint32[N] memory target)
        internal
        pure
        returns (uint256[] memory ids, uint32[] memory harvestDays)
    {
        uint256 n;
        for (uint256 t = 0; t < N; ++t) {
            if (target[t] != 0 && target[t] != start[t]) n++;
        }
        ids = new uint256[](n);
        harvestDays = new uint32[](n);
        uint256 k;
        for (uint256 t = 0; t < N; ++t) {
            if (target[t] != 0 && target[t] != start[t]) {
                ids[k] = t + 1;
                harvestDays[k++] = target[t];
            }
        }
    }

    /// @dev Applies the moves one by one, each time picking one whose target day has room.
    ///      Returns false (and changes nothing more) if every remaining move is blocked: a cycle.
    function _applySingles(uint256[] memory ids, uint32[] memory harvestDays) internal returns (bool) {
        bool[] memory done = new bool[](ids.length);
        for (uint256 step = 0; step < ids.length; ++step) {
            bool moved;
            for (uint256 i = 0; i < ids.length; ++i) {
                if (done[i] || seasons.plannedOnDay(seasonId, harvestDays[i]) >= CAPACITY) continue;
                vm.prank(ayse);
                seasons.chooseHarvestDay(seasonId, ids[i], harvestDays[i]);
                done[i] = moved = true;
                break;
            }
            if (!moved) return false;
        }
        return true;
    }

    function _state()
        internal
        view
        returns (uint32[N] memory days_, uint256[DAYS] memory perDay, uint256 planned)
    {
        for (uint256 t = 0; t < N; ++t) {
            CitrusSeasonManager.TreeSeason memory ts = seasons.getTreeSeason(seasonId, t + 1);
            days_[t] = ts.planned ? ts.harvestDay : 0;
        }
        for (uint256 d = 0; d < DAYS; ++d) {
            perDay[d] = seasons.plannedOnDay(seasonId, FIRST + uint32(d));
        }
        planned = seasons.getSeason(seasonId).planned;
    }

    // ---------------------------------------------------------------------
    // Planning
    // ---------------------------------------------------------------------

    function testFuzz_PlanningBatchMatchesSingles(uint256 startSeed, uint256 targetSeed) public {
        uint32[N] memory start = _randomPlan(startSeed, true);
        uint32[N] memory target = _randomPlan(targetSeed, false);
        _applyStart(start);
        (uint256[] memory ids, uint32[] memory harvestDays) = _moves(start, target);
        vm.assume(ids.length > 0);

        uint256 snap = vm.snapshotState();
        vm.prank(ayse);
        seasons.chooseHarvestDays(seasonId, ids, harvestDays);
        (uint32[N] memory batchDays, uint256[DAYS] memory batchPerDay, uint256 batchPlanned) = _state();
        // The batch always reaches the target exactly.
        for (uint256 t = 0; t < N; ++t) {
            assertEq(batchDays[t], target[t] != 0 ? target[t] : start[t]);
        }

        vm.revertToState(snap);
        if (!_applySingles(ids, harvestDays)) {
            cycles++; // only the batch can do this one
            return;
        }
        (uint32[N] memory singleDays, uint256[DAYS] memory singlePerDay, uint256 singlePlanned) = _state();
        for (uint256 t = 0; t < N; ++t) {
            assertEq(singleDays[t], batchDays[t]);
        }
        for (uint256 d = 0; d < DAYS; ++d) {
            assertEq(singlePerDay[d], batchPerDay[d]);
        }
        assertEq(singlePlanned, batchPlanned);
    }

    function test_PlanningBatch_SwapThatNoSingleOrderCanDo() public {
        uint32[N] memory start = [uint32(90), 90, 91, 91, 92, 92];
        _applyStart(start);
        // Trees 1 and 3 swap days 90 and 91: both full.
        uint256[] memory ids = new uint256[](2);
        uint32[] memory harvestDays = new uint32[](2);
        (ids[0], ids[1], harvestDays[0], harvestDays[1]) = (1, 3, 91, 90);
        uint256 snap = vm.snapshotState();
        assertFalse(_applySingles(ids, harvestDays));
        vm.revertToState(snap);
        vm.prank(ayse);
        seasons.chooseHarvestDays(seasonId, ids, harvestDays);
        assertEq(seasons.getTreeSeason(seasonId, 1).harvestDay, 91);
        assertEq(seasons.getTreeSeason(seasonId, 3).harvestDay, 90);
        assertEq(seasons.plannedOnDay(seasonId, 90), 2);
        assertEq(seasons.plannedOnDay(seasonId, 91), 2);
    }

    /// @dev Revert parity: with someone else's tree or an out-of-window day in it, the batch reverts
    ///      and changes nothing, and the single call for that item reverts too.
    function testFuzz_PlanningBatchRevertsWhenASingleStepWould(uint256 seed, bool foreignTree) public {
        uint32[N] memory target = _randomPlan(seed, false);
        uint256[] memory ids = new uint256[](N + (foreignTree ? 1 : 0));
        uint32[] memory harvestDays = new uint32[](ids.length);
        for (uint256 t = 0; t < N; ++t) {
            (ids[t], harvestDays[t]) = (t + 1, target[t]);
        }
        uint256 bad = seed % N;
        if (foreignTree) {
            (ids[N], harvestDays[N]) = (N + 1, FIRST); // Mehmet's tree
            bad = N;
        } else {
            harvestDays[bad] = FIRST + DAYS; // one day past the window
        }
        (uint32[N] memory before,,) = _state();

        vm.prank(ayse);
        vm.expectRevert();
        seasons.chooseHarvestDays(seasonId, ids, harvestDays);
        (uint32[N] memory afterBatch,,) = _state();
        for (uint256 t = 0; t < N; ++t) {
            assertEq(afterBatch[t], before[t]);
        }

        vm.prank(ayse);
        vm.expectRevert();
        seasons.chooseHarvestDay(seasonId, ids[bad], harvestDays[bad]);
    }

    // ---------------------------------------------------------------------
    // Producer defaults
    // ---------------------------------------------------------------------

    function testFuzz_ProducerBatchMatchesSingles(uint256 startSeed, uint256 targetSeed) public {
        uint32[N] memory start = _randomPlan(startSeed, true);
        uint32[N] memory target = _randomPlan(targetSeed, false);
        _applyStart(start);
        _advanceTo(PLAN_DEADLINE + 1);
        (uint256[] memory ids, uint32[] memory harvestDays) = _moves(start, target);
        vm.assume(ids.length > 0);

        uint256 snap = vm.snapshotState();
        vm.prank(producer);
        seasons.producerSetHarvestDays(seasonId, ids, harvestDays);
        (uint32[N] memory batchDays, uint256[DAYS] memory batchPerDay, uint256 batchPlanned) = _state();

        vm.revertToState(snap);
        bool[] memory done = new bool[](ids.length);
        for (uint256 step = 0; step < ids.length; ++step) {
            bool moved;
            for (uint256 i = 0; i < ids.length; ++i) {
                if (done[i] || seasons.plannedOnDay(seasonId, harvestDays[i]) >= CAPACITY) continue;
                vm.prank(producer);
                seasons.producerSetHarvestDay(seasonId, ids[i], harvestDays[i]);
                done[i] = moved = true;
                break;
            }
            if (!moved) return; // a cycle: batch only
        }
        (uint32[N] memory singleDays, uint256[DAYS] memory singlePerDay, uint256 singlePlanned) = _state();
        for (uint256 t = 0; t < N; ++t) {
            assertEq(singleDays[t], batchDays[t]);
        }
        for (uint256 d = 0; d < DAYS; ++d) {
            assertEq(singlePerDay[d], batchPerDay[d]);
        }
        assertEq(singlePlanned, batchPlanned);
    }

    // ---------------------------------------------------------------------
    // Claims
    // ---------------------------------------------------------------------

    /// @dev Six lots: Ayse's trees harvested in six different weeks.
    function _lots() internal returns (uint256[N] memory lots) {
        uint32[] memory harvestDays = new uint32[](N);
        for (uint256 t = 0; t < N; ++t) {
            harvestDays[t] = uint32(91 + 7 * t);
        }
        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(VALENCIA);
        (cfg.windowStartDay, cfg.windowEndDay, cfg.shelfLifeDays) = (91, uint32(91 + 7 * (N - 1)), 1_000);
        uint256[] memory trees = new uint256[](N);
        for (uint256 t = 0; t < N; ++t) {
            trees[t] = 100 + t;
            _mintTree(ayse, 100 + t, VALENCIA);
        }
        vm.prank(admin);
        uint256 sid = seasons.openSeason(cfg);
        _snapshot(sid, trees);
        vm.prank(ayse);
        seasons.chooseHarvestDays(sid, trees, harvestDays);
        _startHarvest(sid);
        _advanceTo(harvestDays[N - 1]);
        for (uint256 t = 0; t < N; ++t) {
            uint256 r = _submit(sid, trees[t], uint64(10_000 + 1_000 * t));
            _approve(r);
            lots[t] = seasons.getReport(r).lotId;
        }
    }

    function testFuzz_ClaimBatchMatchesSingles(uint8 mask) public {
        vm.assume(mask & 0x3f != 0);
        uint256[N] memory lots = _lots();
        uint256 n;
        for (uint256 t = 0; t < N; ++t) {
            if (mask >> t & 1 == 1) n++;
        }
        uint256[] memory chosen = new uint256[](n);
        uint256 k;
        for (uint256 t = 0; t < N; ++t) {
            if (mask >> t & 1 == 1) chosen[k++] = lots[t];
        }

        uint256 snap = vm.snapshotState();
        vm.prank(ayse);
        seasons.claimBatch(chosen, mehmet);
        uint256[N] memory batchBal;
        uint256[N] memory batchClaimed;
        uint256[N] memory batchOpen;
        for (uint256 t = 0; t < N; ++t) {
            (batchBal[t], batchClaimed[t], batchOpen[t]) =
            (
                harvest.balanceOf(mehmet, lots[t]),
                seasons.lotClaimedGrams(lots[t]),
                seasons.claimable(lots[t], ayse)
            );
        }

        vm.revertToState(snap);
        for (uint256 i = 0; i < chosen.length; ++i) {
            vm.prank(ayse);
            seasons.claim(chosen[i], mehmet);
        }
        for (uint256 t = 0; t < N; ++t) {
            assertEq(harvest.balanceOf(mehmet, lots[t]), batchBal[t]);
            assertEq(seasons.lotClaimedGrams(lots[t]), batchClaimed[t]);
            assertEq(seasons.claimable(lots[t], ayse), batchOpen[t]);
        }
    }
}
