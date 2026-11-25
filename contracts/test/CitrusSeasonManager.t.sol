// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IERC1155Errors} from "@openzeppelin/contracts/interfaces/draft-IERC6093.sol";
import {CitrusTestBase} from "./utils/CitrusTestBase.sol";
import {CitrusSeasonManager} from "../src/CitrusSeasonManager.sol";
import {CitrusTreeNFT} from "../src/CitrusTreeNFT.sol";
import {CitrusHarvestToken} from "../src/CitrusHarvestToken.sol";
import {LotSpec} from "../src/interfaces/ICitrusHarvestToken.sol";

/// @dev A contract wallet that cannot receive ERC-1155 tokens.
contract NonReceiverWallet {}

contract CitrusSeasonManagerTest is CitrusTestBase {
    // ---------------------------------------------------------------------
    // openSeason
    // ---------------------------------------------------------------------

    function test_OpenSeason_StoresConfig() public {
        uint256 seasonId = _openSeason(WASHINGTON);
        CitrusSeasonManager.Season memory s = seasons.getSeason(seasonId);
        assertEq(seasonId, 1);
        assertEq(s.config.cropId, WASHINGTON);
        assertEq(s.config.agreement.beneficiaryShareBps, 7_000);
        assertEq(uint256(s.state), uint256(CitrusSeasonManager.SeasonState.Open));
        assertEq(seasons.seasonIdOf(WASHINGTON, YEAR), seasonId);
    }

    function test_OpenSeason_RevertsOnDuplicateCropYear() public {
        _openSeason(WASHINGTON);
        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(WASHINGTON);
        vm.prank(admin);
        vm.expectRevert(
            abi.encodeWithSelector(CitrusSeasonManager.SeasonAlreadyExists.selector, WASHINGTON, YEAR)
        );
        seasons.openSeason(cfg);
    }

    function test_OpenSeason_RevertsOnInvalidConfig() public {
        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(WASHINGTON);
        cfg.planDeadlineDay = cfg.windowStartDay; // plans must close before harvest window opens
        vm.prank(admin);
        vm.expectRevert(CitrusSeasonManager.InvalidSeasonConfig.selector);
        seasons.openSeason(cfg);

        cfg = _seasonConfig(WASHINGTON);
        cfg.agreement.beneficiaryShareBps = 10_001;
        vm.prank(admin);
        vm.expectRevert(CitrusSeasonManager.InvalidSeasonConfig.selector);
        seasons.openSeason(cfg);
    }

    function test_OpenSeason_RevertsForUnsupportedAgreement() public {
        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(WASHINGTON);
        // Fixed-fee and hybrid agreements are supported since M11 (ProducerAgreements.t.sol).
        cfg.agreement.kind = CitrusSeasonManager.AgreementKind.None;
        vm.prank(admin);
        vm.expectRevert(
            abi.encodeWithSelector(
                CitrusSeasonManager.AgreementNotSupported.selector, CitrusSeasonManager.AgreementKind.None
            )
        );
        seasons.openSeason(cfg);
    }

    function test_OpenSeason_RevertsForNonAdmin() public {
        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(WASHINGTON);
        vm.prank(producer);
        _expectUnauthorized(producer, DEFAULT_ADMIN_ROLE);
        seasons.openSeason(cfg);
    }

    // ---------------------------------------------------------------------
    // Capacity and Open-only configuration
    // ---------------------------------------------------------------------

    /// @dev One window day with room for one tree.
    function _tightConfig(uint16 cropId) internal view returns (CitrusSeasonManager.SeasonConfig memory cfg) {
        cfg = _seasonConfig(cropId);
        cfg.windowStartDay = 100;
        cfg.windowEndDay = 100;
        cfg.dailyCapacity = 1;
    }

    function test_OpenSeason_RevertsWhenTheWindowCannotHoldEveryTree() public {
        _mintTree(ayse, 1, WASHINGTON);
        _mintTree(mehmet, 2, WASHINGTON);
        CitrusSeasonManager.SeasonConfig memory cfg = _tightConfig(WASHINGTON);
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.InsufficientCapacity.selector, 1, 2));
        seasons.openSeason(cfg);

        cfg.windowEndDay = 101; // 2 days x 1 tree: exactly enough
        vm.prank(admin);
        seasons.openSeason(cfg);
    }

    function test_BeginSnapshot_RechecksCapacityForTreesMintedAfterOpening() public {
        _mintTree(ayse, 1, WASHINGTON);
        vm.prank(admin);
        uint256 seasonId = seasons.openSeason(_tightConfig(WASHINGTON));
        _mintTree(mehmet, 2, WASHINGTON);

        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.InsufficientCapacity.selector, 1, 2));
        seasons.beginSnapshot(seasonId);

        // The way out: widen the window while the season is still Open, then snapshot.
        CitrusSeasonManager.SeasonConfig memory cfg = _tightConfig(WASHINGTON);
        cfg.dailyCapacity = 2;
        vm.prank(admin);
        seasons.updateSeasonConfig(seasonId, cfg);
        _snapshot(seasonId, _ids(1, 2));
        assertEq(seasons.getSeason(seasonId).treeCount, 2);
    }

    function test_UpdateSeasonConfig_ChangesAnOpenSeason() public {
        _mintTree(ayse, 1, WASHINGTON);
        uint256 seasonId = _openSeason(WASHINGTON);
        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(WASHINGTON);
        cfg.windowStartDay = 95;
        cfg.windowEndDay = 130;
        cfg.planDeadlineDay = 85;
        cfg.dailyCapacity = 3;
        cfg.agreement.beneficiaryShareBps = 6_000;

        vm.expectEmit(true, false, false, true, address(seasons));
        emit CitrusSeasonManager.SeasonConfigUpdated(seasonId, cfg);
        vm.prank(admin);
        seasons.updateSeasonConfig(seasonId, cfg);

        CitrusSeasonManager.SeasonConfig memory stored = seasons.getSeason(seasonId).config;
        assertEq(stored.windowStartDay, 95);
        assertEq(stored.windowEndDay, 130);
        assertEq(stored.dailyCapacity, 3);
        assertEq(stored.agreement.beneficiaryShareBps, 6_000);
    }

    function test_UpdateSeasonConfig_KeepsCropAndYearAndValidates() public {
        _mintTree(ayse, 1, WASHINGTON);
        _mintTree(mehmet, 2, WASHINGTON);
        uint256 seasonId = _openSeason(WASHINGTON);

        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(VALENCIA);
        vm.prank(admin);
        vm.expectRevert(CitrusSeasonManager.SeasonKeyChanged.selector);
        seasons.updateSeasonConfig(seasonId, cfg);

        cfg = _seasonConfig(WASHINGTON);
        cfg.marketingYear = YEAR + 1;
        vm.prank(admin);
        vm.expectRevert(CitrusSeasonManager.SeasonKeyChanged.selector);
        seasons.updateSeasonConfig(seasonId, cfg);

        cfg = _seasonConfig(WASHINGTON);
        cfg.planDeadlineDay = cfg.windowStartDay;
        vm.prank(admin);
        vm.expectRevert(CitrusSeasonManager.InvalidSeasonConfig.selector);
        seasons.updateSeasonConfig(seasonId, cfg);

        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.InsufficientCapacity.selector, 1, 2));
        seasons.updateSeasonConfig(seasonId, _tightConfig(WASHINGTON));
    }

    function test_UpdateSeasonConfig_IsFinalOnceTheSnapshotStarts() public {
        _mintTree(ayse, 1, WASHINGTON);
        uint256 seasonId = _openSeason(WASHINGTON);
        vm.prank(admin);
        seasons.beginSnapshot(seasonId);

        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(WASHINGTON);
        vm.prank(admin);
        vm.expectRevert(
            abi.encodeWithSelector(
                CitrusSeasonManager.WrongSeasonState.selector,
                CitrusSeasonManager.SeasonState.Open,
                CitrusSeasonManager.SeasonState.Snapshotting
            )
        );
        seasons.updateSeasonConfig(seasonId, cfg);
    }

    function test_UpdateSeasonConfig_RevertsForNonAdmin() public {
        uint256 seasonId = _openSeason(WASHINGTON);
        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(WASHINGTON);
        vm.prank(producer);
        _expectUnauthorized(producer, DEFAULT_ADMIN_ROLE);
        seasons.updateSeasonConfig(seasonId, cfg);

        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.UnknownSeason.selector, 9));
        seasons.updateSeasonConfig(9, cfg);
    }

    // ---------------------------------------------------------------------
    // Snapshot
    // ---------------------------------------------------------------------

    function test_Snapshot_FreezesRecordsAndUnfreezes() public {
        _mintTree(ayse, 1, WASHINGTON);
        _mintTree(mehmet, 2, WASHINGTON);
        uint256 seasonId = _openSeason(WASHINGTON);

        vm.prank(admin);
        seasons.beginSnapshot(seasonId);
        assertTrue(trees.cropFrozen(WASHINGTON));
        assertEq(seasons.getSeason(seasonId).treeCount, 2);

        // Owners cannot move trees while the snapshot runs.
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusTreeNFT.CropTransfersFrozen.selector, 1, WASHINGTON));
        trees.transferFrom(ayse, buyer, 1);

        // Anyone can record batches; an incomplete snapshot cannot be finalized.
        vm.prank(buyer);
        seasons.snapshotBatch(seasonId, _ids(1));
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.SnapshotIncomplete.selector, 1, 2));
        seasons.finalizeSnapshot(seasonId);

        seasons.snapshotBatch(seasonId, _ids(2));
        vm.prank(admin);
        seasons.finalizeSnapshot(seasonId);

        assertFalse(trees.cropFrozen(WASHINGTON));
        assertEq(seasons.getTreeSeason(seasonId, 1).beneficiary, ayse);
        assertEq(seasons.getTreeSeason(seasonId, 2).beneficiary, mehmet);
        assertEq(uint256(seasons.getSeason(seasonId).state), uint256(CitrusSeasonManager.SeasonState.Locked));
    }

    function test_Snapshot_BeneficiaryStaysAfterNftSale() public {
        _mintTree(ayse, 42, WASHINGTON);
        uint256 seasonId = _openSeason(WASHINGTON);
        _snapshot(seasonId, _ids(42));

        vm.prank(ayse);
        trees.transferFrom(ayse, mehmet, 42);

        assertEq(trees.ownerOf(42), mehmet);
        assertEq(seasons.getTreeSeason(seasonId, 42).beneficiary, ayse);
    }

    function test_SnapshotBatch_RevertsOnDuplicateOrWrongCrop() public {
        _mintTree(ayse, 1, WASHINGTON);
        _mintTree(ayse, 2, VALENCIA);
        uint256 seasonId = _openSeason(WASHINGTON);
        vm.prank(admin);
        seasons.beginSnapshot(seasonId);

        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.TreeNotInCrop.selector, 2, WASHINGTON));
        seasons.snapshotBatch(seasonId, _ids(2));

        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.AlreadySnapshotted.selector, 1));
        seasons.snapshotBatch(seasonId, _ids(1, 1));
    }

    function test_BeginSnapshot_RevertsWithoutTrees() public {
        uint256 seasonId = _openSeason(WASHINGTON);
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.NoTreesForCrop.selector, WASHINGTON));
        seasons.beginSnapshot(seasonId);
    }

    // ---------------------------------------------------------------------
    // Harvest planning
    // ---------------------------------------------------------------------

    function test_ChooseHarvestDay_OnlyBeneficiaryWithinWindowBeforeDeadline() public {
        _mintTree(ayse, 1, WASHINGTON);
        uint256 seasonId = _openSeason(WASHINGTON);
        _snapshot(seasonId, _ids(1));

        vm.prank(mehmet);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.NotBeneficiary.selector, mehmet, ayse));
        seasons.chooseHarvestDay(seasonId, 1, 100);

        vm.prank(ayse);
        vm.expectRevert(
            abi.encodeWithSelector(
                CitrusSeasonManager.DayOutsideWindow.selector, 121, WINDOW_START, WINDOW_END
            )
        );
        seasons.chooseHarvestDay(seasonId, 1, 121);

        vm.prank(ayse);
        seasons.chooseHarvestDay(seasonId, 1, 100);
        vm.prank(ayse);
        seasons.chooseHarvestDay(seasonId, 1, 101); // changing is allowed before the deadline

        assertEq(seasons.getTreeSeason(seasonId, 1).harvestDay, 101);
        assertEq(seasons.plannedOnDay(seasonId, 100), 0);
        assertEq(seasons.plannedOnDay(seasonId, 101), 1);
        assertEq(seasons.getSeason(seasonId).planned, 1);

        _advanceTo(PLAN_DEADLINE + 1);
        vm.prank(ayse);
        vm.expectRevert(
            abi.encodeWithSelector(
                CitrusSeasonManager.PlanDeadlinePassed.selector, PLAN_DEADLINE, PLAN_DEADLINE + 1
            )
        );
        seasons.chooseHarvestDay(seasonId, 1, 102);
    }

    function test_ChooseHarvestDay_RespectsDailyCapacity() public {
        _mintTree(ayse, 1, WASHINGTON);
        _mintTree(ayse, 2, WASHINGTON);
        _mintTree(ayse, 3, WASHINGTON);
        uint256 seasonId = _openSeason(WASHINGTON);
        uint256[] memory ids = new uint256[](3);
        (ids[0], ids[1], ids[2]) = (1, 2, 3);
        _snapshot(seasonId, ids);

        vm.startPrank(ayse);
        seasons.chooseHarvestDay(seasonId, 1, 100);
        seasons.chooseHarvestDay(seasonId, 2, 100);
        vm.expectRevert(
            abi.encodeWithSelector(CitrusSeasonManager.DayAtCapacity.selector, 100, DAILY_CAPACITY)
        );
        seasons.chooseHarvestDay(seasonId, 3, 100);
        vm.stopPrank();
    }

    function test_StartHarvest_RequiresDeadlineAndAllTreesPlanned() public {
        _mintTree(ayse, 1, WASHINGTON);
        _mintTree(mehmet, 2, WASHINGTON);
        uint256 seasonId = _openSeason(WASHINGTON);
        _snapshot(seasonId, _ids(1, 2));
        vm.prank(ayse);
        seasons.chooseHarvestDay(seasonId, 1, 100);

        vm.prank(admin);
        vm.expectRevert(
            abi.encodeWithSelector(CitrusSeasonManager.PlanDeadlineNotPassed.selector, PLAN_DEADLINE, 0)
        );
        seasons.startHarvest(seasonId);

        _advanceTo(PLAN_DEADLINE + 1);
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.UnplannedTrees.selector, 1, 2));
        seasons.startHarvest(seasonId);

        // Mehmet never picked a day: the producer assigns a default.
        vm.prank(producer);
        seasons.producerSetHarvestDay(seasonId, 2, 105);

        vm.prank(admin);
        seasons.startHarvest(seasonId);
        assertEq(
            uint256(seasons.getSeason(seasonId).state), uint256(CitrusSeasonManager.SeasonState.Harvesting)
        );
    }

    function test_ProducerSetHarvestDay_RevertsBeforeDeadlineOrForNonProducer() public {
        _mintTree(ayse, 1, WASHINGTON);
        uint256 seasonId = _openSeason(WASHINGTON);
        _snapshot(seasonId, _ids(1));

        vm.prank(producer);
        vm.expectRevert(
            abi.encodeWithSelector(CitrusSeasonManager.PlanDeadlineNotPassed.selector, PLAN_DEADLINE, 0)
        );
        seasons.producerSetHarvestDay(seasonId, 1, 100);

        _advanceTo(PLAN_DEADLINE + 1);
        vm.prank(ayse);
        _expectUnauthorized(ayse, PRODUCER_ROLE);
        seasons.producerSetHarvestDay(seasonId, 1, 100);
    }

    function test_ProducerSetHarvestDay_CannotMoveAPlanIntoThePast() public {
        uint256 seasonId = _harvestingSeasonWithTree(ayse, 1, 120);
        _advanceTo(110);

        vm.prank(producer);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.DayInPast.selector, 90, 110));
        seasons.producerSetHarvestDay(seasonId, 1, 90);

        // Today itself and later days are fine (e.g. harvesting earlier than planned, or a rain delay).
        vm.prank(producer);
        seasons.producerSetHarvestDay(seasonId, 1, 110);
        vm.prank(producer);
        seasons.producerSetHarvestDay(seasonId, 1, 115);
        assertEq(seasons.getTreeSeason(seasonId, 1).harvestDay, 115);

        // A harvest that already happened is reported late on its planned day.
        _advanceTo(118);
        uint256 reportId = _submit(seasonId, 1, 50_000);
        assertEq(seasons.getReport(reportId).treeId, 1);
    }

    // ---------------------------------------------------------------------
    // Reports
    // ---------------------------------------------------------------------

    function test_SubmitReport_RevertsBeforeHarvestDay() public {
        uint256 seasonId = _harvestingSeasonWithTree(ayse, 1, 100);
        vm.prank(producer);
        vm.expectRevert(
            abi.encodeWithSelector(CitrusSeasonManager.HarvestDayNotReached.selector, 100, PLAN_DEADLINE + 1)
        );
        seasons.submitReport(seasonId, 1, 73_470, GRADE_A, bytes32(0));
    }

    function test_SubmitReport_OnlyOneOpenReportPerTree() public {
        uint256 seasonId = _harvestingSeasonWithTree(ayse, 1, 100);
        _advanceTo(100);
        uint256 reportId = _submit(seasonId, 1, 73_470);

        vm.prank(producer);
        vm.expectRevert(
            abi.encodeWithSelector(
                CitrusSeasonManager.ReportAlreadyOpen.selector,
                reportId,
                CitrusSeasonManager.ReportStatus.Pending
            )
        );
        seasons.submitReport(seasonId, 1, 1, GRADE_A, bytes32(0));
    }

    function test_ApproveReport_RevertsForSubmitter() public {
        uint256 seasonId = _harvestingSeasonWithTree(ayse, 1, 100);
        vm.prank(admin);
        seasons.grantRole(AUDITOR_ROLE, producer); // same person holds both roles
        _advanceTo(100);
        uint256 reportId = _submit(seasonId, 1, 73_470);

        vm.prank(producer);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.SelfApproval.selector, producer));
        seasons.approveReport(reportId);
    }

    function test_ApproveReport_RevertsForNonAuditor() public {
        uint256 seasonId = _harvestingSeasonWithTree(ayse, 1, 100);
        _advanceTo(100);
        uint256 reportId = _submit(seasonId, 1, 73_470);
        vm.prank(ayse);
        _expectUnauthorized(ayse, AUDITOR_ROLE);
        seasons.approveReport(reportId);
    }

    function test_ApproveReport_SplitsIntoClaimableAndAssignsWeeklyLot() public {
        uint256 seasonId = _harvestingSeasonWithTree(ayse, 1, 100);
        _advanceTo(100);
        uint256 reportId = _submit(seasonId, 1, 73_470);
        _approve(reportId);

        uint256 lotId = seasons.getReport(reportId).lotId;
        assertEq(lotId, 1);
        assertEq(seasons.claimable(lotId, ayse), 51_429);
        assertEq(seasons.claimable(lotId, producer), 22_041);
        assertEq(seasons.lotApprovedGrams(lotId), 73_470);
        assertEq(harvest.totalSupply(lotId), 0, "approval must not mint");

        // Day 100 is in week 14 (days 98..104); expiry = week end + shelf life.
        LotSpec memory spec = harvest.lotSpec(lotId);
        assertEq(spec.harvestWeek, 14);
        assertEq(spec.expiryDay, 104 + SHELF_LIFE);
        assertEq(spec.cropId, WASHINGTON);
        assertEq(spec.locationId, LOCATION_KUMLUCA);
    }

    function test_ApproveReport_SameWeekTreesShareLot() public {
        _mintTree(ayse, 1, WASHINGTON);
        _mintTree(mehmet, 2, WASHINGTON);
        uint256 seasonId = _openSeason(WASHINGTON);
        _snapshot(seasonId, _ids(1, 2));
        vm.prank(ayse);
        seasons.chooseHarvestDay(seasonId, 1, 99);
        vm.prank(mehmet);
        seasons.chooseHarvestDay(seasonId, 2, 103);
        _startHarvest(seasonId);

        _advanceTo(103);
        uint256 r1 = _submit(seasonId, 1, 40_000);
        uint256 r2 = _submit(seasonId, 2, 60_000);
        _approve(r1);
        _approve(r2);

        uint256 lotId = seasons.getReport(r1).lotId;
        assertEq(seasons.getReport(r2).lotId, lotId);
        assertEq(seasons.lotApprovedGrams(lotId), 100_000);
        assertEq(seasons.claimable(lotId, producer), 12_000 + 18_000);
    }

    function test_RejectThenResubmit() public {
        uint256 seasonId = _harvestingSeasonWithTree(ayse, 1, 100);
        _advanceTo(100);
        uint256 first = _submit(seasonId, 1, 99_000);

        vm.prank(auditor);
        seasons.rejectReport(first, keccak256("scale not calibrated"));
        assertEq(uint256(seasons.getReport(first).status), uint256(CitrusSeasonManager.ReportStatus.Rejected));

        uint256 second = _submit(seasonId, 1, 73_470);
        _approve(second);
        vm.prank(auditor);
        vm.expectRevert(
            abi.encodeWithSelector(
                CitrusSeasonManager.ReportNotPending.selector,
                second,
                CitrusSeasonManager.ReportStatus.Approved
            )
        );
        seasons.approveReport(second);
    }

    function test_ZeroGramHarvest_ApprovesWithoutLot() public {
        uint256 seasonId = _harvestingSeasonWithTree(ayse, 1, 100);
        _advanceTo(100);
        uint256 reportId = _submit(seasonId, 1, 0);
        _approve(reportId);

        assertEq(seasons.getReport(reportId).lotId, 0);
        assertEq(harvest.lotCount(), 0);
        vm.prank(admin);
        seasons.finalizeSeason(seasonId);
        assertEq(
            uint256(seasons.getSeason(seasonId).state), uint256(CitrusSeasonManager.SeasonState.Finalized)
        );
    }

    function test_FinalizeSeason_RevertsWithOutstandingReports() public {
        uint256 seasonId = _harvestingSeasonWithTree(ayse, 1, 100);
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.ReportsOutstanding.selector, 0, 1));
        seasons.finalizeSeason(seasonId);
    }

    // ---------------------------------------------------------------------
    // Claims
    // ---------------------------------------------------------------------

    function _approvedLot() internal returns (uint256 lotId) {
        uint256 seasonId = _harvestingSeasonWithTree(ayse, 1, 100);
        _advanceTo(100);
        uint256 reportId = _submit(seasonId, 1, 73_470);
        _approve(reportId);
        lotId = seasons.getReport(reportId).lotId;
    }

    function test_Claim_MintsToChosenRecipientOnce() public {
        uint256 lotId = _approvedLot();
        address coldWallet = makeAddr("ayseColdWallet");

        vm.prank(ayse);
        seasons.claim(lotId, coldWallet);
        assertEq(harvest.balanceOf(coldWallet, lotId), 51_429);
        assertEq(seasons.claimable(lotId, ayse), 0);
        assertEq(seasons.lotClaimedGrams(lotId), 51_429);

        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.NothingToClaim.selector, lotId, ayse));
        seasons.claim(lotId, ayse);
    }

    function test_Claim_ToNonReceiverRevertsAndKeepsBalance() public {
        uint256 lotId = _approvedLot();
        NonReceiverWallet wallet = new NonReceiverWallet();

        vm.prank(ayse);
        vm.expectRevert(
            abi.encodeWithSelector(IERC1155Errors.ERC1155InvalidReceiver.selector, address(wallet))
        );
        seasons.claim(lotId, address(wallet));
        assertEq(seasons.claimable(lotId, ayse), 51_429);

        // Retry with a compatible address.
        vm.prank(ayse);
        seasons.claim(lotId, ayse);
        assertEq(harvest.balanceOf(ayse, lotId), 51_429);
    }

    function test_Claim_AfterExpiryReverts() public {
        uint256 lotId = _approvedLot();
        _advanceTo(104 + SHELF_LIFE + 1);
        vm.prank(ayse);
        vm.expectRevert(
            abi.encodeWithSelector(
                CitrusHarvestToken.LotExpired.selector, lotId, 104 + SHELF_LIFE, 104 + SHELF_LIFE + 1
            )
        );
        seasons.claim(lotId, ayse);
    }

    function testFuzz_SplitHarvest_PreservesTotal(uint64 grams, uint16 bps) public view {
        bps = uint16(bound(bps, 0, 10_000));
        (uint256 b, uint256 p) = seasons.splitHarvest(grams, bps);
        assertEq(b + p, grams);
        assertEq(b, uint256(grams) * bps / 10_000);
    }
}
