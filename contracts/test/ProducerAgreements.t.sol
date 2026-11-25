// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Vm} from "forge-std/Vm.sol";
import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import {IERC20Errors} from "@openzeppelin/contracts/interfaces/draft-IERC6093.sol";
import {ReentrancyGuardTransient} from "@openzeppelin/contracts/utils/ReentrancyGuardTransient.sol";
import {CitrusTestBase} from "./utils/CitrusTestBase.sol";
import {CitrusSeasonManager} from "../src/CitrusSeasonManager.sol";

/// @dev A SIM stand-in whose transferFrom calls back into the season manager once.
contract ReentrantSIM is ERC20 {
    CitrusSeasonManager internal target;
    uint256 internal seasonId;
    uint256[] internal treeIds;

    constructor() ERC20("Reentrant SIM", "RSIM") {}

    function mint(address to, uint256 amount) external {
        _mint(to, amount);
    }

    function arm(CitrusSeasonManager target_, uint256 seasonId_, uint256 treeId) external {
        target = target_;
        seasonId = seasonId_;
        treeIds = [treeId];
    }

    function transferFrom(address from, address to, uint256 value) public override returns (bool) {
        CitrusSeasonManager t = target;
        if (address(t) != address(0)) {
            target = CitrusSeasonManager(address(0));
            t.payServiceFees(seasonId, treeIds);
        }
        return super.transferFrom(from, to, value);
    }
}

/// @notice Fixed-fee and hybrid producer agreements (M11.1, ADR-0013): configuration, service fee
///         payments and the forfeited share of an unpaid tree on approval.
contract ProducerAgreementsTest is CitrusTestBase {
    CitrusSeasonManager.AgreementKind internal constant NONE = CitrusSeasonManager.AgreementKind.None;
    CitrusSeasonManager.AgreementKind internal constant SHARE =
    CitrusSeasonManager.AgreementKind.HarvestShare;
    CitrusSeasonManager.AgreementKind internal constant FIXED = CitrusSeasonManager.AgreementKind.FixedFee;
    CitrusSeasonManager.AgreementKind internal constant HYBRID = CitrusSeasonManager.AgreementKind.Hybrid;
    uint16 internal constant HYBRID_BPS = 7_000;
    uint256 internal constant MAX_FEE = type(uint128).max;

    address internal stranger = makeAddr("stranger");

    // ---------------------------------------------------------------------
    // Helpers
    // ---------------------------------------------------------------------

    function _openFee(uint16 cropId, CitrusSeasonManager.AgreementKind kind)
        internal
        returns (uint256 seasonId)
    {
        uint16 bps = kind == FIXED ? 10_000 : HYBRID_BPS;
        vm.prank(admin);
        seasonId = seasons.openSeason(_feeConfig(cropId, kind, bps, FEE));
    }

    function _ownerOf(uint256 treeId) internal view returns (address) {
        if (treeId <= 2) return ayse;
        return treeId == 3 ? mehmet : producer;
    }

    /// @dev Trees 1-2 Ayse, 3 Mehmet, 4 the producer; a Locked fee season; everyone approved for fees.
    function _lockedFeeSeason(CitrusSeasonManager.AgreementKind kind) internal returns (uint256 seasonId) {
        uint256[] memory ids = new uint256[](4);
        for (uint256 t = 1; t <= 4; ++t) {
            _mintTree(_ownerOf(t), t, WASHINGTON);
            ids[t - 1] = t;
        }
        seasonId = _openFee(WASHINGTON, kind);
        _snapshot(seasonId, ids);
        _approveSimForFees(ayse);
        _approveSimForFees(mehmet);
        _approveSimForFees(buyer);
        _approveSimForFees(producer);
    }

    /// @dev Every tree on its own day of the first harvest week (one lot), harvest started, day 100.
    function _toHarvest(uint256 seasonId) internal {
        for (uint256 t = 1; t <= 4; ++t) {
            vm.prank(_ownerOf(t));
            seasons.chooseHarvestDay(seasonId, t, uint32(90 + t));
        }
        _startHarvest(seasonId);
        _advanceTo(100);
    }

    function _pay(address payer, uint256 seasonId, uint256[] memory treeIds) internal {
        vm.prank(payer);
        seasons.payServiceFees(seasonId, treeIds);
    }

    function _expectInvalid(CitrusSeasonManager.SeasonConfig memory cfg) internal {
        vm.prank(admin);
        vm.expectRevert(CitrusSeasonManager.InvalidSeasonConfig.selector);
        seasons.openSeason(cfg);
    }

    function _wrongState(CitrusSeasonManager.SeasonState actual) internal pure returns (bytes memory) {
        return abi.encodeWithSelector(
            CitrusSeasonManager.WrongSeasonState.selector, CitrusSeasonManager.SeasonState.Locked, actual
        );
    }

    /// @dev Approves with the logs recorded; returns how many shares were forfeited and the last grams.
    function _approveRecording(uint256 reportId) internal returns (uint256 count, uint256 grams) {
        vm.recordLogs();
        _approve(reportId);
        Vm.Log[] memory logs = vm.getRecordedLogs();
        for (uint256 i = 0; i < logs.length; ++i) {
            if (
                logs[i].emitter == address(seasons)
                    && logs[i].topics[0] == CitrusSeasonManager.ShareForfeited.selector
            ) {
                count++;
                (, grams) = abi.decode(logs[i].data, (address, uint256));
            }
        }
    }

    // ---------------------------------------------------------------------
    // Configuration
    // ---------------------------------------------------------------------

    function test_OpenSeason_AcceptsFixedFeeAndHybrid() public {
        uint256 fixedSeason = _openFee(WASHINGTON, FIXED);
        uint256 hybridSeason = _openFee(VALENCIA, HYBRID);
        CitrusSeasonManager.ProducerAgreement memory a = seasons.getSeason(fixedSeason).config.agreement;
        assertEq(uint256(a.kind), uint256(FIXED));
        assertEq(a.beneficiaryShareBps, 10_000);
        assertEq(a.fixedFeeWei, FEE);
        a = seasons.getSeason(hybridSeason).config.agreement;
        assertEq(uint256(a.kind), uint256(HYBRID));
        assertEq(a.beneficiaryShareBps, HYBRID_BPS);
        assertEq(a.fixedFeeWei, FEE);
    }

    function test_OpenSeason_RejectsAnInvalidFixedFee() public {
        _expectInvalid(_feeConfig(WASHINGTON, FIXED, 10_000, 0));
        _expectInvalid(_feeConfig(WASHINGTON, FIXED, 9_999, FEE));
        _expectInvalid(_feeConfig(WASHINGTON, FIXED, 10_000, MAX_FEE + 1));
        // The largest fee is accepted.
        vm.prank(admin);
        seasons.openSeason(_feeConfig(WASHINGTON, FIXED, 10_000, MAX_FEE));
    }

    function test_OpenSeason_RejectsAnInvalidHybrid() public {
        _expectInvalid(_feeConfig(WASHINGTON, HYBRID, 0, FEE));
        _expectInvalid(_feeConfig(WASHINGTON, HYBRID, 10_000, FEE));
        _expectInvalid(_feeConfig(WASHINGTON, HYBRID, HYBRID_BPS, 0));
        _expectInvalid(_feeConfig(WASHINGTON, HYBRID, HYBRID_BPS, MAX_FEE + 1));
        vm.prank(admin);
        seasons.openSeason(_feeConfig(WASHINGTON, HYBRID, 9_999, MAX_FEE));
    }

    function test_UpdateSeasonConfig_ChangesTheKindOnlyWhileOpen() public {
        _mintTree(ayse, 1, WASHINGTON);
        uint256 seasonId = _openSeason(WASHINGTON);
        vm.prank(admin);
        seasons.updateSeasonConfig(seasonId, _feeConfig(WASHINGTON, HYBRID, HYBRID_BPS, FEE));
        assertEq(uint256(seasons.getSeason(seasonId).config.agreement.kind), uint256(HYBRID));

        vm.prank(admin);
        seasons.beginSnapshot(seasonId);
        vm.prank(admin);
        vm.expectRevert(
            abi.encodeWithSelector(
                CitrusSeasonManager.WrongSeasonState.selector,
                CitrusSeasonManager.SeasonState.Open,
                CitrusSeasonManager.SeasonState.Snapshotting
            )
        );
        seasons.updateSeasonConfig(seasonId, _feeConfig(WASHINGTON, FIXED, 10_000, FEE));
    }

    // ---------------------------------------------------------------------
    // payServiceFees
    // ---------------------------------------------------------------------

    function test_PayServiceFees_PaysTheProducerDirectly() public {
        uint256 seasonId = _lockedFeeSeason(HYBRID);
        uint256 supply = sim.totalSupply();
        uint256 ayseBefore = sim.balanceOf(ayse);
        uint256 producerBefore = sim.balanceOf(producer);

        vm.expectEmit(true, true, true, true, address(seasons));
        emit CitrusSeasonManager.ServiceFeePaid(seasonId, 1, ayse, producer, FEE);
        vm.expectEmit(true, true, true, true, address(seasons));
        emit CitrusSeasonManager.ServiceFeePaid(seasonId, 2, ayse, producer, FEE);
        _pay(ayse, seasonId, _ids(1, 2));

        assertEq(sim.balanceOf(ayse), ayseBefore - 2 * FEE);
        assertEq(sim.balanceOf(producer), producerBefore + 2 * FEE);
        assertEq(sim.balanceOf(address(seasons)), 0);
        assertEq(sim.totalSupply(), supply);
        assertTrue(seasons.feePaid(seasonId, 1));
        assertTrue(seasons.feePaid(seasonId, 2));
        assertFalse(seasons.feePaid(seasonId, 3));
        assertEq(seasons.feeDue(seasonId, 1), 0);
        assertEq(seasons.feeDue(seasonId, 3), FEE);
    }

    /// No role: anyone may pay any tree's fee, and the event names the payer.
    function test_PayServiceFees_AnyoneMayPay() public {
        uint256 seasonId = _lockedFeeSeason(FIXED);
        vm.prank(admin);
        sim.mint(stranger, FEE, "test");
        _approveSimForFees(stranger);

        vm.expectEmit(true, true, true, true, address(seasons));
        emit CitrusSeasonManager.ServiceFeePaid(seasonId, 3, stranger, producer, FEE);
        _pay(stranger, seasonId, _ids(3));
        assertEq(sim.balanceOf(stranger), 0);
        assertEq(seasons.feeDue(seasonId, 3), 0);
    }

    function test_PayServiceFees_RevertsOutsideLocked() public {
        _mintTree(ayse, 1, WASHINGTON);
        uint256 seasonId = _openFee(WASHINGTON, FIXED);
        _approveSimForFees(ayse);
        vm.prank(ayse);
        vm.expectRevert(_wrongState(CitrusSeasonManager.SeasonState.Open));
        seasons.payServiceFees(seasonId, _ids(1));

        vm.prank(admin);
        seasons.beginSnapshot(seasonId);
        seasons.snapshotBatch(seasonId, _ids(1));
        vm.prank(ayse);
        vm.expectRevert(_wrongState(CitrusSeasonManager.SeasonState.Snapshotting));
        seasons.payServiceFees(seasonId, _ids(1));

        vm.prank(admin);
        seasons.finalizeSnapshot(seasonId);
        vm.prank(ayse);
        seasons.chooseHarvestDay(seasonId, 1, 100);
        _startHarvest(seasonId);
        vm.prank(ayse);
        vm.expectRevert(_wrongState(CitrusSeasonManager.SeasonState.Harvesting));
        seasons.payServiceFees(seasonId, _ids(1));

        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.UnknownSeason.selector, 99));
        seasons.payServiceFees(99, _ids(1));
    }

    function test_PayServiceFees_OpenUntilThePlanDeadlineInclusive() public {
        uint256 seasonId = _lockedFeeSeason(FIXED);
        _advanceTo(PLAN_DEADLINE);
        _pay(ayse, seasonId, _ids(1));

        _advanceTo(PLAN_DEADLINE + 1);
        // Still Locked: only the deadline stops the payment.
        assertEq(uint256(seasons.getSeason(seasonId).state), uint256(CitrusSeasonManager.SeasonState.Locked));
        vm.prank(ayse);
        vm.expectRevert(
            abi.encodeWithSelector(
                CitrusSeasonManager.FeeDeadlinePassed.selector, PLAN_DEADLINE, PLAN_DEADLINE + 1
            )
        );
        seasons.payServiceFees(seasonId, _ids(2));
        assertEq(seasons.feeDue(seasonId, 2), FEE);
    }

    function test_PayServiceFees_RevertsWhenNoFeeIsDue() public {
        // A harvest-share season charges no fee.
        _mintTree(ayse, 9, VALENCIA);
        uint256 shareSeason = _openSeason(VALENCIA);
        _snapshot(shareSeason, _ids(9));
        _approveSimForFees(ayse);
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.FeeNotDue.selector, shareSeason, 9));
        seasons.payServiceFees(shareSeason, _ids(9));

        // The producer's own tree is not charged; a batch with it fails as a whole.
        uint256 seasonId = _lockedFeeSeason(HYBRID);
        uint256 before = sim.balanceOf(ayse);
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.FeeNotDue.selector, seasonId, 4));
        seasons.payServiceFees(seasonId, _ids(1, 4));
        assertFalse(seasons.feePaid(seasonId, 1));
        assertEq(sim.balanceOf(ayse), before);
        assertEq(seasons.feeDue(seasonId, 4), 0);
    }

    function test_PayServiceFees_RevertsOnASecondPaymentAllOrNothing() public {
        uint256 seasonId = _lockedFeeSeason(FIXED);
        _pay(ayse, seasonId, _ids(1));
        uint256 before = sim.balanceOf(ayse);

        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.FeeAlreadyPaid.selector, 1));
        seasons.payServiceFees(seasonId, _ids(1, 2));
        assertFalse(seasons.feePaid(seasonId, 2));
        assertEq(sim.balanceOf(ayse), before);
    }

    function test_PayServiceFees_RevertsForTreesOutsideTheSeason() public {
        uint256 seasonId = _lockedFeeSeason(FIXED);
        _mintTree(ayse, 9, VALENCIA);
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.TreeNotInSeason.selector, 9));
        seasons.payServiceFees(seasonId, _ids(9));
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.TreeNotInSeason.selector, 77));
        seasons.payServiceFees(seasonId, _ids(77));
    }

    function test_PayServiceFees_RevertsOnABadBatch() public {
        uint256 seasonId = _lockedFeeSeason(FIXED);
        vm.prank(ayse);
        vm.expectRevert(CitrusSeasonManager.EmptyBatch.selector);
        seasons.payServiceFees(seasonId, new uint256[](0));

        uint256[] memory tooMany = new uint256[](51);
        for (uint256 i = 0; i < 51; ++i) {
            tooMany[i] = i + 1;
        }
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.BatchTooLarge.selector, 51, 50));
        seasons.payServiceFees(seasonId, tooMany);

        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.IdsNotAscending.selector, 1));
        seasons.payServiceFees(seasonId, _ids(1, 1));
    }

    function test_PayServiceFees_RevertsWithoutAllowanceOrBalance() public {
        uint256 seasonId = _lockedFeeSeason(FIXED);
        vm.prank(mehmet);
        sim.approve(address(seasons), 0);
        vm.prank(mehmet);
        vm.expectRevert(
            abi.encodeWithSelector(IERC20Errors.ERC20InsufficientAllowance.selector, address(seasons), 0, FEE)
        );
        seasons.payServiceFees(seasonId, _ids(3));
        assertFalse(seasons.feePaid(seasonId, 3));

        _approveSimForFees(stranger);
        vm.prank(stranger);
        vm.expectRevert(
            abi.encodeWithSelector(IERC20Errors.ERC20InsufficientBalance.selector, stranger, 0, FEE)
        );
        seasons.payServiceFees(seasonId, _ids(3));
        assertFalse(seasons.feePaid(seasonId, 3));
    }

    function test_PayServiceFees_IsNonReentrant() public {
        ReentrantSIM token = new ReentrantSIM();
        vm.startPrank(admin);
        CitrusSeasonManager other = new CitrusSeasonManager(admin, clock, trees, harvest, token);
        trees.grantRole(SEASON_MANAGER_ROLE, address(other));
        trees.mint(ayse, 1, VALENCIA);
        uint256 seasonId = other.openSeason(_feeConfig(VALENCIA, FIXED, 10_000, FEE));
        other.beginSnapshot(seasonId);
        other.snapshotBatch(seasonId, _ids(1));
        other.finalizeSnapshot(seasonId);
        vm.stopPrank();
        token.mint(ayse, FEE);
        vm.prank(ayse);
        token.approve(address(other), FEE);
        token.arm(other, seasonId, 1);

        vm.prank(ayse);
        vm.expectRevert(ReentrancyGuardTransient.ReentrancyGuardReentrantCall.selector);
        other.payServiceFees(seasonId, _ids(1));
        assertFalse(other.feePaid(seasonId, 1));
    }

    // ---------------------------------------------------------------------
    // approveReport: split and forfeited share
    // ---------------------------------------------------------------------

    function test_ApproveReport_FixedFeePaidGivesTheWholeHarvest() public {
        uint256 seasonId = _lockedFeeSeason(FIXED);
        _pay(ayse, seasonId, _ids(1));
        _toHarvest(seasonId);
        uint256 reportId = _submit(seasonId, 1, 73_470);
        (uint256 forfeits,) = _approveRecording(reportId);

        uint256 lotId = seasons.getReport(reportId).lotId;
        assertEq(forfeits, 0);
        assertEq(seasons.claimable(lotId, ayse), 73_470);
        assertEq(seasons.claimable(lotId, producer), 0);
        assertEq(seasons.lotApprovedGrams(lotId), 73_470);
    }

    function test_ApproveReport_FixedFeeUnpaidForfeitsTheShare() public {
        uint256 seasonId = _lockedFeeSeason(FIXED);
        _toHarvest(seasonId);
        uint256 reportId = _submit(seasonId, 1, 73_470);

        vm.expectEmit(true, true, true, true, address(seasons));
        emit CitrusSeasonManager.ShareForfeited(reportId, seasonId, 1, ayse, 73_470);
        _approve(reportId);

        uint256 lotId = seasons.getReport(reportId).lotId;
        assertEq(seasons.claimable(lotId, ayse), 0);
        assertEq(seasons.claimable(lotId, producer), 73_470);
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.NothingToClaim.selector, lotId, ayse));
        seasons.claim(lotId, ayse);
    }

    function test_ApproveReport_HybridPaidSplitsRoundingDown() public {
        uint256 seasonId = _lockedFeeSeason(HYBRID);
        _pay(ayse, seasonId, _ids(1));
        _toHarvest(seasonId);
        uint256 reportId = _submit(seasonId, 1, 73_471);

        vm.expectEmit(true, true, false, false, address(seasons));
        emit CitrusSeasonManager.ReportApproved(reportId, auditor, 0, 0, 0);
        (uint256 forfeits,) = _approveRecording(reportId);

        uint256 lotId = seasons.getReport(reportId).lotId;
        assertEq(forfeits, 0);
        assertEq(seasons.claimable(lotId, ayse), 51_429); // floor(73,471 x 0.7)
        assertEq(seasons.claimable(lotId, producer), 22_042);
        assertEq(seasons.claimable(lotId, ayse) + seasons.claimable(lotId, producer), 73_471);
    }

    function test_ApproveReport_HybridUnpaidForfeitsTheBeneficiaryShare() public {
        uint256 seasonId = _lockedFeeSeason(HYBRID);
        _toHarvest(seasonId);
        uint256 reportId = _submit(seasonId, 1, 73_471);
        (uint256 forfeits, uint256 grams) = _approveRecording(reportId);

        uint256 lotId = seasons.getReport(reportId).lotId;
        assertEq(forfeits, 1);
        assertEq(grams, 51_429);
        assertEq(seasons.claimable(lotId, ayse), 0);
        assertEq(seasons.claimable(lotId, producer), 73_471);
        assertEq(seasons.lotApprovedGrams(lotId), 73_471);
    }

    /// A third party's payment keeps the beneficiary's share.
    function test_ApproveReport_PaidByAnotherKeepsTheShare() public {
        uint256 seasonId = _lockedFeeSeason(HYBRID);
        _pay(buyer, seasonId, _ids(3));
        _toHarvest(seasonId);
        uint256 reportId = _submit(seasonId, 3, 10_000);
        (uint256 forfeits,) = _approveRecording(reportId);
        assertEq(forfeits, 0);
        assertEq(seasons.claimable(seasons.getReport(reportId).lotId, mehmet), 7_000);
    }

    function test_ApproveReport_ProducersOwnTreeIsNeverForfeited() public {
        uint256 seasonId = _lockedFeeSeason(HYBRID);
        _toHarvest(seasonId);
        uint256 reportId = _submit(seasonId, 4, 50_001);
        (uint256 forfeits,) = _approveRecording(reportId);
        assertEq(forfeits, 0);
        assertEq(seasons.claimable(seasons.getReport(reportId).lotId, producer), 50_001);
    }

    function test_ApproveReport_ZeroHarvestStillRecordsTheForfeit() public {
        uint256 seasonId = _lockedFeeSeason(HYBRID);
        _pay(ayse, seasonId, _ids(2));
        _toHarvest(seasonId);

        uint256 unpaid = _submit(seasonId, 1, 0);
        vm.expectEmit(true, true, true, true, address(seasons));
        emit CitrusSeasonManager.ShareForfeited(unpaid, seasonId, 1, ayse, 0);
        _approve(unpaid);
        assertEq(seasons.getReport(unpaid).lotId, 0);

        (uint256 forfeits,) = _approveRecording(_submit(seasonId, 2, 0));
        assertEq(forfeits, 0);
    }

    function test_ApproveReport_HarvestShareNeverForfeits() public {
        uint256 seasonId = _harvestingSeasonWithTree(ayse, 1, 100);
        _advanceTo(100);
        uint256 reportId = _submit(seasonId, 1, 10_000);
        (uint256 forfeits,) = _approveRecording(reportId);
        assertEq(forfeits, 0);
        assertEq(seasons.claimable(seasons.getReport(reportId).lotId, ayse), 7_000);
    }

    /// The forfeit is decided at approval: a rejected report forfeits nothing, its replacement does.
    function test_ApproveReport_ForfeitIsDecidedOnApproval() public {
        uint256 seasonId = _lockedFeeSeason(FIXED);
        _toHarvest(seasonId);
        uint256 first = _submit(seasonId, 1, 10_000);
        vm.prank(auditor);
        seasons.rejectReport(first, bytes32("weight"));
        uint256 second = _submit(seasonId, 1, 9_000);
        (uint256 forfeits, uint256 grams) = _approveRecording(second);
        assertEq(forfeits, 1);
        assertEq(grams, 9_000);
    }

    function test_ApproveReport_ForfeitRequiresTheAuditor() public {
        uint256 seasonId = _lockedFeeSeason(FIXED);
        _toHarvest(seasonId);
        uint256 reportId = _submit(seasonId, 1, 10_000);
        vm.prank(stranger);
        _expectUnauthorized(stranger, AUDITOR_ROLE);
        seasons.approveReport(reportId);
    }

    // ---------------------------------------------------------------------
    // feeDue
    // ---------------------------------------------------------------------

    function test_FeeDue_FollowsTheTreeSeason() public {
        for (uint256 t = 1; t <= 4; ++t) {
            _mintTree(_ownerOf(t), t, WASHINGTON);
        }
        uint256 seasonId = _openFee(WASHINGTON, HYBRID);
        assertEq(seasons.feeDue(seasonId, 1), 0, "before the snapshot");
        uint256[] memory ids = new uint256[](4);
        for (uint256 t = 1; t <= 4; ++t) {
            ids[t - 1] = t;
        }
        _snapshot(seasonId, ids);
        assertEq(seasons.feeDue(seasonId, 1), FEE);
        assertEq(seasons.feeDue(seasonId, 4), 0, "producer's own tree");

        _approveSimForFees(ayse);
        _pay(ayse, seasonId, _ids(1));
        assertEq(seasons.feeDue(seasonId, 1), 0, "paid");

        _advanceTo(PLAN_DEADLINE + 1);
        assertEq(seasons.feeDue(seasonId, 2), FEE, "still due after the deadline");
        assertEq(seasons.feeDue(99, 1), 0, "unknown season");

        _mintTree(ayse, 9, VALENCIA);
        uint256 shareSeason = _openSeason(VALENCIA);
        _snapshot(shareSeason, _ids(9));
        assertEq(seasons.feeDue(shareSeason, 9), 0, "harvest share");
    }

    // ---------------------------------------------------------------------
    // Fuzz
    // ---------------------------------------------------------------------

    /// §8.5 #33: the payer loses exactly what the producer gains; the manager holds no SIM.
    function testFuzz_PayServiceFees_ConservesSim(uint8 nSeed, uint256 fee) public {
        uint256 n = bound(nSeed, 1, 50);
        fee = bound(fee, 1, MAX_FEE);
        uint256[] memory ids = new uint256[](n);
        for (uint256 i = 0; i < n; ++i) {
            ids[i] = i + 1;
            _mintTree(ayse, i + 1, WASHINGTON);
        }
        vm.prank(admin);
        uint256 seasonId = seasons.openSeason(_feeConfig(WASHINGTON, FIXED, 10_000, fee));
        _snapshot(seasonId, ids);
        vm.prank(admin);
        sim.mint(stranger, fee * n, "test");
        _approveSimForFees(stranger);
        uint256 supply = sim.totalSupply();
        uint256 producerBefore = sim.balanceOf(producer);

        _pay(stranger, seasonId, ids);

        assertEq(sim.balanceOf(stranger), 0);
        assertEq(sim.balanceOf(producer) - producerBefore, fee * n);
        assertEq(sim.balanceOf(address(seasons)), 0);
        assertEq(sim.totalSupply(), supply);
        for (uint256 i = 0; i < n; ++i) {
            assertEq(seasons.feeDue(seasonId, ids[i]), 0);
        }
    }

    /// §8.5 #5 and #34: the claimable parts add up to the approved grams; an unpaid tree's share goes
    /// to the producer and the event carries what the beneficiary would have received.
    function testFuzz_ApproveReport_SplitAndForfeit(uint64 grams, uint16 bpsSeed, bool paid, bool fixedFee)
        public
    {
        grams = uint64(bound(grams, 1, type(uint64).max));
        CitrusSeasonManager.AgreementKind kind = fixedFee ? FIXED : HYBRID;
        uint16 bps = fixedFee ? 10_000 : uint16(bound(bpsSeed, 1, 9_999));
        _mintTree(ayse, 1, WASHINGTON);
        vm.prank(admin);
        uint256 seasonId = seasons.openSeason(_feeConfig(WASHINGTON, kind, bps, FEE));
        _snapshot(seasonId, _ids(1));
        if (paid) {
            _approveSimForFees(ayse);
            _pay(ayse, seasonId, _ids(1));
        }
        vm.prank(ayse);
        seasons.chooseHarvestDay(seasonId, 1, 100);
        _startHarvest(seasonId);
        _advanceTo(100);
        uint256 reportId = _submit(seasonId, 1, grams);
        (uint256 forfeits, uint256 forfeited) = _approveRecording(reportId);

        uint256 lotId = seasons.getReport(reportId).lotId;
        uint256 share = uint256(grams) * bps / 10_000;
        uint256 toAyse = seasons.claimable(lotId, ayse);
        uint256 toProducer = seasons.claimable(lotId, producer);
        assertEq(toAyse + toProducer, grams);
        assertEq(seasons.lotApprovedGrams(lotId), grams);
        if (paid) {
            assertEq(forfeits, 0);
            assertEq(toAyse, share);
        } else {
            assertEq(forfeits, 1);
            assertEq(forfeited, share);
            assertEq(toAyse, 0);
        }
    }

    /// Accepted exactly when the per-kind rule of ADR-0013 holds (computed here independently).
    function testFuzz_OpenSeason_AgreementRules(uint8 kindSeed, uint256 bpsSeed, uint256 feeSeed) public {
        CitrusSeasonManager.AgreementKind kind = CitrusSeasonManager.AgreementKind(kindSeed % 4);
        // Bias toward the edges: 0, 10,000 and the fee limit.
        uint256 b = bpsSeed % 4;
        uint16 bps = b == 0
            ? 0
            : b == 1 ? 10_000 : b == 2 ? uint16(bound(bpsSeed, 10_001, 65_535)) : uint16(bpsSeed % 10_001);
        uint256 f = feeSeed % 4;
        uint256 fee = f == 0
            ? 0
            : f == 1
                ? MAX_FEE
                : f == 2 ? bound(feeSeed, MAX_FEE + 1, type(uint256).max) : bound(feeSeed, 1, MAX_FEE);

        bool feeOk = fee > 0 && fee <= MAX_FEE;
        bool ok;
        if (kind == SHARE) ok = bps <= 10_000 && fee == 0;
        else if (kind == FIXED) ok = bps == 10_000 && feeOk;
        else if (kind == HYBRID) ok = bps > 0 && bps < 10_000 && feeOk;

        CitrusSeasonManager.SeasonConfig memory cfg = _feeConfig(WASHINGTON, kind, bps, fee);
        vm.prank(admin);
        if (kind == NONE) {
            vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.AgreementNotSupported.selector, NONE));
        } else if (!ok) {
            vm.expectRevert(CitrusSeasonManager.InvalidSeasonConfig.selector);
        }
        seasons.openSeason(cfg);
    }
}
