// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {CitrusTestBase} from "./utils/CitrusTestBase.sol";
import {SimClock} from "../src/SimClock.sol";
import {MockSIM} from "../src/MockSIM.sol";
import {CitrusTreeNFT} from "../src/CitrusTreeNFT.sol";
import {CitrusHarvestToken} from "../src/CitrusHarvestToken.sol";
import {CitrusSeasonManager} from "../src/CitrusSeasonManager.sol";
import {CitrusMarketplace} from "../src/CitrusMarketplace.sol";
import {CitrusPriceFeed} from "../src/CitrusPriceFeed.sol";
import {HalBuyer} from "../src/HalBuyer.sol";
import {ISimClock} from "../src/interfaces/ISimClock.sol";
import {ICitrusTreeNFT} from "../src/interfaces/ICitrusTreeNFT.sol";
import {ICitrusHarvestToken} from "../src/interfaces/ICitrusHarvestToken.sol";

/// @notice Low-priority M1 hardening: constructor addresses, season config limits, season-bound
///         producer, report submitter in the event.
contract HardeningTest is CitrusTestBase {
    address internal otherProducer = makeAddr("otherProducer");

    // ---------------------------------------------------------------------
    // Constructors reject the zero address
    // ---------------------------------------------------------------------

    function test_Constructors_RejectZeroAddresses() public {
        vm.expectRevert(SimClock.ZeroAddress.selector);
        new SimClock(address(0));
        vm.expectRevert(MockSIM.ZeroAddress.selector);
        new MockSIM(address(0));
        vm.expectRevert(CitrusTreeNFT.ZeroAddress.selector);
        new CitrusTreeNFT(address(0), "");
        vm.expectRevert(CitrusHarvestToken.ZeroAddress.selector);
        new CitrusHarvestToken(admin, ISimClock(address(0)), "");
        vm.expectRevert(CitrusSeasonManager.ZeroAddress.selector);
        new CitrusSeasonManager(admin, clock, ICitrusTreeNFT(address(0)), harvest, sim);
        vm.expectRevert(CitrusSeasonManager.ZeroAddress.selector);
        new CitrusSeasonManager(admin, clock, trees, ICitrusHarvestToken(address(0)), sim);
        vm.expectRevert(CitrusSeasonManager.ZeroAddress.selector);
        new CitrusSeasonManager(admin, clock, trees, harvest, IERC20(address(0)));
        vm.expectRevert(CitrusMarketplace.ZeroAddress.selector);
        new CitrusMarketplace(address(0), clock, sim, trees, harvest, treasury, 100);
        vm.expectRevert(CitrusMarketplace.ZeroAddress.selector);
        new CitrusMarketplace(admin, ISimClock(address(0)), sim, trees, harvest, treasury, 100);
        vm.expectRevert(CitrusPriceFeed.ZeroAddress.selector);
        new CitrusPriceFeed(admin, ISimClock(address(0)), 14, 3_000);
        vm.expectRevert(HalBuyer.ZeroAddress.selector);
        new HalBuyer(admin, sim, CitrusHarvestToken(address(0)), clock);
    }

    // ---------------------------------------------------------------------
    // Season configuration
    // ---------------------------------------------------------------------

    function test_OpenSeason_RejectsAShelfLifeThatWouldOverflowTheLotLastDay() public {
        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(WASHINGTON);
        cfg.shelfLifeDays = type(uint32).max;
        vm.prank(admin);
        vm.expectRevert(CitrusSeasonManager.InvalidSeasonConfig.selector);
        seasons.openSeason(cfg);

        // The largest shelf life that still fits: windowEnd + 6 + shelfLife == uint32 max.
        cfg.shelfLifeDays = type(uint32).max - WINDOW_END - 6;
        vm.prank(admin);
        seasons.openSeason(cfg);
    }

    function test_OpenSeason_RejectsAFixedFeeOnAHarvestShareAgreement() public {
        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(WASHINGTON);
        cfg.agreement.fixedFeeWei = 1;
        vm.prank(admin);
        vm.expectRevert(CitrusSeasonManager.InvalidSeasonConfig.selector);
        seasons.openSeason(cfg);
    }

    // ---------------------------------------------------------------------
    // The producer role works only in the producer's own seasons
    // ---------------------------------------------------------------------

    function test_ProducerActions_RequireTheSeasonsOwnProducer() public {
        vm.prank(admin);
        seasons.grantRole(PRODUCER_ROLE, otherProducer);
        uint256 seasonId = _harvestingSeasonWithTree(ayse, 1, 100);

        vm.prank(otherProducer);
        vm.expectRevert(
            abi.encodeWithSelector(CitrusSeasonManager.NotSeasonProducer.selector, otherProducer, producer)
        );
        seasons.producerSetHarvestDay(seasonId, 1, 101);

        _advanceTo(100);
        vm.prank(otherProducer);
        vm.expectRevert(
            abi.encodeWithSelector(CitrusSeasonManager.NotSeasonProducer.selector, otherProducer, producer)
        );
        seasons.submitReport(seasonId, 1, 50_000, GRADE_A, bytes32("r"));

        // The season's own producer still can.
        _submit(seasonId, 1, 50_000);
    }

    // ---------------------------------------------------------------------
    // The report event names the real submitter
    // ---------------------------------------------------------------------

    function test_ReportSubmitted_CarriesTheSubmitter() public {
        uint256 seasonId = _harvestingSeasonWithTree(ayse, 1, 100);
        _advanceTo(100);
        vm.expectEmit(true, true, true, true, address(seasons));
        emit CitrusSeasonManager.ReportSubmitted(1, seasonId, 1, 50_000, GRADE_A, bytes32("r"), producer);
        vm.prank(producer);
        seasons.submitReport(seasonId, 1, 50_000, GRADE_A, bytes32("r"));
    }
}
