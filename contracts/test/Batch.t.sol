// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {console} from "forge-std/console.sol";
import {ReentrancyGuardTransient} from "@openzeppelin/contracts/utils/ReentrancyGuardTransient.sol";
import {IERC1155Receiver} from "@openzeppelin/contracts/token/ERC1155/IERC1155Receiver.sol";
import {IERC1155Errors} from "@openzeppelin/contracts/interfaces/draft-IERC6093.sol";
import {CitrusTestBase} from "./utils/CitrusTestBase.sol";
import {CitrusSeasonManager} from "../src/CitrusSeasonManager.sol";
import {CitrusHarvestToken} from "../src/CitrusHarvestToken.sol";

/// @dev A wallet that cannot receive ERC-1155 tokens.
contract PlainWallet {}

/// @dev Receives lot tokens and tries to claim again from the receive hook.
contract ReclaimingReceiver is IERC1155Receiver {
    CitrusSeasonManager internal immutable seasons;
    uint256[] internal lots;

    constructor(CitrusSeasonManager seasons_, uint256[] memory lots_) {
        seasons = seasons_;
        lots = lots_;
    }

    function onERC1155Received(address, address, uint256, uint256, bytes calldata) external returns (bytes4) {
        seasons.claimBatch(lots, address(this));
        return this.onERC1155Received.selector;
    }

    function onERC1155BatchReceived(address, address, uint256[] calldata, uint256[] calldata, bytes calldata)
        external
        pure
        returns (bytes4)
    {
        return this.onERC1155BatchReceived.selector;
    }

    function supportsInterface(bytes4 interfaceId) external pure returns (bool) {
        return interfaceId == type(IERC1155Receiver).interfaceId;
    }
}

/// @notice ADR-0011: chooseHarvestDays, producerSetHarvestDays and claimBatch.
contract BatchTest is CitrusTestBase {
    // ---------------------------------------------------------------------
    // Helpers
    // ---------------------------------------------------------------------

    /// @dev `n` Washington trees (ids 1..n) for `owner`, season opened with `capacity`, snapshotted.
    function _lockedSeason(address owner, uint256 n, uint16 capacity) internal returns (uint256 seasonId) {
        uint256[] memory ids = new uint256[](n);
        for (uint256 i = 0; i < n; ++i) {
            ids[i] = i + 1;
            _mintTree(owner, i + 1, WASHINGTON);
        }
        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(WASHINGTON);
        cfg.dailyCapacity = capacity;
        vm.prank(admin);
        seasonId = seasons.openSeason(cfg);
        _snapshot(seasonId, ids);
    }

    function _days(uint32 a, uint32 b) internal pure returns (uint32[] memory d) {
        d = new uint32[](2);
        d[0] = a;
        d[1] = b;
    }

    function _days(uint32 a) internal pure returns (uint32[] memory d) {
        d = new uint32[](1);
        d[0] = a;
    }

    // ---------------------------------------------------------------------
    // chooseHarvestDays
    // ---------------------------------------------------------------------

    function test_ChooseHarvestDays_SwapsTwoFullDays() public {
        uint256 seasonId = _lockedSeason(ayse, 2, 1);
        vm.startPrank(ayse);
        seasons.chooseHarvestDay(seasonId, 1, 100);
        seasons.chooseHarvestDay(seasonId, 2, 101);
        // One by one the swap is impossible: the target day is full.
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.DayAtCapacity.selector, 101, 1));
        seasons.chooseHarvestDay(seasonId, 1, 101);

        vm.expectEmit(true, true, false, true, address(seasons));
        emit CitrusSeasonManager.HarvestDayChosen(seasonId, 1, 101);
        seasons.chooseHarvestDays(seasonId, _ids(1, 2), _days(101, 100));
        vm.stopPrank();

        assertEq(seasons.getTreeSeason(seasonId, 1).harvestDay, 101);
        assertEq(seasons.getTreeSeason(seasonId, 2).harvestDay, 100);
        assertEq(seasons.plannedOnDay(seasonId, 100), 1);
        assertEq(seasons.plannedOnDay(seasonId, 101), 1);
        assertEq(seasons.getSeason(seasonId).planned, 2);
    }

    function test_ChooseHarvestDays_IsAllOrNothing() public {
        uint256 seasonId = _lockedSeason(ayse, 2, 1);
        vm.startPrank(ayse);
        seasons.chooseHarvestDay(seasonId, 1, 100);
        seasons.chooseHarvestDay(seasonId, 2, 101);
        // Both onto day 102 with capacity 1: the second placement fails, the first must roll back.
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.DayAtCapacity.selector, 102, 1));
        seasons.chooseHarvestDays(seasonId, _ids(1, 2), _days(102, 102));
        vm.stopPrank();

        assertEq(seasons.getTreeSeason(seasonId, 1).harvestDay, 100);
        assertEq(seasons.getTreeSeason(seasonId, 2).harvestDay, 101);
        assertEq(seasons.plannedOnDay(seasonId, 100), 1);
        assertEq(seasons.plannedOnDay(seasonId, 102), 0);
    }

    function test_ChooseHarvestDays_MatchesSingleCalls() public {
        uint256 seasonId = _lockedSeason(ayse, 4, 2);
        uint256[] memory ids = new uint256[](4);
        uint32[] memory plan = new uint32[](4);
        (ids[0], ids[1], ids[2], ids[3]) = (1, 2, 3, 4);
        (plan[0], plan[1], plan[2], plan[3]) = (95, 95, 96, 120);

        uint256 state = vm.snapshotState();
        vm.startPrank(ayse);
        for (uint256 i = 0; i < 4; ++i) {
            seasons.chooseHarvestDay(seasonId, ids[i], plan[i]);
        }
        vm.stopPrank();
        uint32[4] memory single;
        for (uint256 i = 0; i < 4; ++i) {
            single[i] = seasons.getTreeSeason(seasonId, ids[i]).harvestDay;
        }
        uint256 planned = seasons.getSeason(seasonId).planned;
        uint16[3] memory onDay = [
            seasons.plannedOnDay(seasonId, 95),
            seasons.plannedOnDay(seasonId, 96),
            seasons.plannedOnDay(seasonId, 120)
        ];

        vm.revertToState(state);
        vm.prank(ayse);
        seasons.chooseHarvestDays(seasonId, ids, plan);
        for (uint256 i = 0; i < 4; ++i) {
            assertEq(seasons.getTreeSeason(seasonId, ids[i]).harvestDay, single[i]);
        }
        assertEq(seasons.getSeason(seasonId).planned, planned);
        assertEq(seasons.plannedOnDay(seasonId, 95), onDay[0]);
        assertEq(seasons.plannedOnDay(seasonId, 96), onDay[1]);
        assertEq(seasons.plannedOnDay(seasonId, 120), onDay[2]);
    }

    function test_ChooseHarvestDays_RejectsBadBatches() public {
        uint256 seasonId = _lockedSeason(ayse, 2, 2);
        vm.startPrank(ayse);
        vm.expectRevert(CitrusSeasonManager.EmptyBatch.selector);
        seasons.chooseHarvestDays(seasonId, new uint256[](0), new uint32[](0));

        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.LengthMismatch.selector, 2, 1));
        seasons.chooseHarvestDays(seasonId, _ids(1, 2), _days(100));

        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.IdsNotAscending.selector, 1));
        seasons.chooseHarvestDays(seasonId, _ids(2, 1), _days(100, 101));

        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.IdsNotAscending.selector, 1));
        seasons.chooseHarvestDays(seasonId, _ids(1, 1), _days(100, 101));

        uint256 tooMany = seasons.MAX_BATCH() + 1;
        vm.expectRevert(
            abi.encodeWithSelector(CitrusSeasonManager.BatchTooLarge.selector, tooMany, tooMany - 1)
        );
        seasons.chooseHarvestDays(seasonId, new uint256[](tooMany), new uint32[](tooMany));

        vm.expectRevert(
            abi.encodeWithSelector(
                CitrusSeasonManager.DayOutsideWindow.selector, 89, WINDOW_START, WINDOW_END
            )
        );
        seasons.chooseHarvestDays(seasonId, _ids(1, 2), _days(100, 89));
        vm.stopPrank();
    }

    function test_ChooseHarvestDays_EveryTreeMustBeTheCallers() public {
        uint256 seasonId = _lockedSeason(ayse, 1, 2);
        _mintTree(mehmet, 2, WASHINGTON); // minted after the snapshot: not in the season
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.TreeNotInSeason.selector, 2));
        seasons.chooseHarvestDays(seasonId, _ids(1, 2), _days(100, 101));

        vm.prank(mehmet);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.NotBeneficiary.selector, mehmet, ayse));
        seasons.chooseHarvestDays(seasonId, _ids(1), _days(100));
        assertFalse(seasons.getTreeSeason(seasonId, 1).planned);
    }

    function test_ChooseHarvestDays_ClosesAtThePlanDeadline() public {
        uint256 seasonId = _lockedSeason(ayse, 1, 2);
        _advanceTo(PLAN_DEADLINE + 1);
        vm.prank(ayse);
        vm.expectRevert(
            abi.encodeWithSelector(
                CitrusSeasonManager.PlanDeadlinePassed.selector, PLAN_DEADLINE, PLAN_DEADLINE + 1
            )
        );
        seasons.chooseHarvestDays(seasonId, _ids(1), _days(100));
    }

    // ---------------------------------------------------------------------
    // producerSetHarvestDays
    // ---------------------------------------------------------------------

    function test_ProducerSetHarvestDays_AssignsDefaultsInOneStep() public {
        uint256 seasonId = _lockedSeason(ayse, 2, 1);
        _advanceTo(PLAN_DEADLINE + 1);
        vm.expectEmit(true, true, false, true, address(seasons));
        emit CitrusSeasonManager.HarvestDaySetByProducer(seasonId, 1, 0, 90);
        vm.prank(producer);
        seasons.producerSetHarvestDays(seasonId, _ids(1, 2), _days(90, 91));
        assertEq(seasons.getSeason(seasonId).planned, 2);

        vm.prank(admin);
        seasons.startHarvest(seasonId);
    }

    function test_ProducerSetHarvestDays_KeepsTheSingleRules() public {
        uint256 seasonId = _lockedSeason(ayse, 2, 2);
        vm.prank(producer);
        vm.expectRevert(
            abi.encodeWithSelector(CitrusSeasonManager.PlanDeadlineNotPassed.selector, PLAN_DEADLINE, 0)
        );
        seasons.producerSetHarvestDays(seasonId, _ids(1, 2), _days(100, 101));

        _advanceTo(95);
        vm.prank(producer);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.DayInPast.selector, 94, 95));
        seasons.producerSetHarvestDays(seasonId, _ids(1, 2), _days(100, 94));

        address other = makeAddr("otherProducer");
        vm.prank(admin);
        seasons.grantRole(PRODUCER_ROLE, other);
        vm.prank(other);
        vm.expectRevert(
            abi.encodeWithSelector(CitrusSeasonManager.NotSeasonProducer.selector, other, producer)
        );
        seasons.producerSetHarvestDays(seasonId, _ids(1, 2), _days(100, 101));

        vm.prank(ayse);
        _expectUnauthorized(ayse, PRODUCER_ROLE);
        seasons.producerSetHarvestDays(seasonId, _ids(1, 2), _days(100, 101));

        // A tree with an open report cannot be moved, so the whole batch fails.
        vm.prank(producer);
        seasons.producerSetHarvestDays(seasonId, _ids(1, 2), _days(95, 100));
        vm.prank(admin);
        seasons.startHarvest(seasonId);
        _submit(seasonId, 1, 40_000);
        vm.prank(producer);
        vm.expectRevert(
            abi.encodeWithSelector(
                CitrusSeasonManager.ReportAlreadyOpen.selector, 1, CitrusSeasonManager.ReportStatus.Pending
            )
        );
        seasons.producerSetHarvestDays(seasonId, _ids(1, 2), _days(110, 110));
        assertEq(seasons.getTreeSeason(seasonId, 2).harvestDay, 100);
    }

    // ---------------------------------------------------------------------
    // claimBatch
    // ---------------------------------------------------------------------

    /// @dev Ayse's two trees harvested in different weeks: two lots with a share each.
    function _twoLots() internal returns (uint256 lotA, uint256 lotB) {
        uint256 seasonId = _lockedSeason(ayse, 2, 2);
        vm.prank(ayse);
        seasons.chooseHarvestDays(seasonId, _ids(1, 2), _days(100, 110));
        _startHarvest(seasonId);
        _advanceTo(110);
        uint256 r1 = _submit(seasonId, 1, 40_000);
        uint256 r2 = _submit(seasonId, 2, 50_000);
        _approve(r1);
        _approve(r2);
        lotA = seasons.getReport(r1).lotId;
        lotB = seasons.getReport(r2).lotId;
        assertTrue(lotA < lotB);
    }

    function test_ClaimBatch_ClaimsEveryLotInOneStep() public {
        (uint256 lotA, uint256 lotB) = _twoLots();
        uint256 shareA = seasons.claimable(lotA, ayse);
        uint256 shareB = seasons.claimable(lotB, ayse);
        assertEq(shareA, 28_000); // floor(40 kg x 70%)
        assertEq(shareB, 35_000);

        vm.prank(ayse);
        seasons.claimBatch(_ids(lotA, lotB), mehmet);

        assertEq(harvest.balanceOf(mehmet, lotA), shareA);
        assertEq(harvest.balanceOf(mehmet, lotB), shareB);
        assertEq(seasons.claimable(lotA, ayse), 0);
        assertEq(seasons.lotClaimedGrams(lotA), shareA);
        assertEq(seasons.lotClaimedGrams(lotB), shareB);
    }

    function test_ClaimBatch_RevertsWholeBatchWhenOneLotHasNoShare() public {
        (uint256 lotA, uint256 lotB) = _twoLots();
        vm.prank(ayse);
        seasons.claim(lotB, ayse);

        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.NothingToClaim.selector, lotB, ayse));
        seasons.claimBatch(_ids(lotA, lotB), ayse);
        assertEq(seasons.claimable(lotA, ayse), 28_000, "first lot must roll back");

        // Someone without a share cannot claim anything.
        vm.prank(buyer);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.NothingToClaim.selector, lotA, buyer));
        seasons.claimBatch(_ids(lotA), buyer);
    }

    function test_ClaimBatch_RevertsForExpiredLotsAndBadRecipients() public {
        (uint256 lotA, uint256 lotB) = _twoLots();
        vm.startPrank(ayse);
        vm.expectRevert(CitrusSeasonManager.ZeroRecipient.selector);
        seasons.claimBatch(_ids(lotA, lotB), address(0));

        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.IdsNotAscending.selector, 1));
        seasons.claimBatch(_ids(lotB, lotA), ayse);

        PlainWallet wallet = new PlainWallet();
        vm.expectRevert(
            abi.encodeWithSelector(IERC1155Errors.ERC1155InvalidReceiver.selector, address(wallet))
        );
        seasons.claimBatch(_ids(lotA, lotB), address(wallet));
        vm.stopPrank();

        // Lot A (week 14) expires on day 7 * 14 + 6 + 30 = 134; lot B one week later.
        _advanceTo(135);
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusHarvestToken.LotExpired.selector, lotA, 134, 135));
        seasons.claimBatch(_ids(lotA, lotB), ayse);
        assertEq(seasons.claimable(lotB, ayse), 35_000, "the live lot must roll back too");
    }

    function test_ClaimBatch_CannotBeReenteredFromTheReceiver() public {
        (uint256 lotA, uint256 lotB) = _twoLots();
        ReclaimingReceiver receiver = new ReclaimingReceiver(seasons, _ids(lotA, lotB));
        vm.prank(ayse);
        vm.expectRevert(ReentrancyGuardTransient.ReentrancyGuardReentrantCall.selector);
        seasons.claimBatch(_ids(lotA, lotB), address(receiver));
    }

    // ---------------------------------------------------------------------
    // Gas (informational)
    // ---------------------------------------------------------------------

    function test_Gas_TenTreesSingleVersusBatch() public {
        uint256 seasonId = _lockedSeason(ayse, 10, 2);
        uint256[] memory ids = new uint256[](10);
        uint32[] memory plan = new uint32[](10);
        for (uint256 i = 0; i < 10; ++i) {
            ids[i] = i + 1;
            plan[i] = uint32(90 + i / 2);
        }
        uint256 state = vm.snapshotState();
        vm.startPrank(ayse);
        uint256 before = gasleft();
        for (uint256 i = 0; i < 10; ++i) {
            seasons.chooseHarvestDay(seasonId, ids[i], plan[i]);
        }
        uint256 single = before - gasleft();
        vm.stopPrank();

        vm.revertToState(state);
        vm.prank(ayse);
        before = gasleft();
        seasons.chooseHarvestDays(seasonId, ids, plan);
        uint256 batch = before - gasleft();
        console.log("10 trees, execution gas: single calls", single, "batch", batch);
        assertLt(batch, single);
    }
}
