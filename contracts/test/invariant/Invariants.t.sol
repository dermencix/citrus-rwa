// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {CitrusTestBase} from "../utils/CitrusTestBase.sol";
import {SimClock} from "../../src/SimClock.sol";
import {MockSIM} from "../../src/MockSIM.sol";
import {CitrusHarvestToken} from "../../src/CitrusHarvestToken.sol";
import {CitrusSeasonManager} from "../../src/CitrusSeasonManager.sol";
import {CitrusMarketplace} from "../../src/CitrusMarketplace.sol";

/// @notice Random actor actions against an approved lot: claim, list, buy, transfer, burn and clock moves.
contract CitrusHandler is Test {
    SimClock internal clock;
    MockSIM internal sim;
    CitrusHarvestToken internal harvest;
    CitrusSeasonManager internal seasons;
    CitrusMarketplace internal market;
    uint256 internal lotId;
    address[] internal actors;

    // Ghost state
    uint256 public ghostBurned;
    uint256 public transfersAfterExpiry;
    uint256 public mintsAfterExpiry;
    bool public clockWentBack;

    constructor(
        SimClock clock_,
        MockSIM sim_,
        CitrusHarvestToken harvest_,
        CitrusSeasonManager seasons_,
        CitrusMarketplace market_,
        uint256 lotId_,
        address[] memory actors_
    ) {
        clock = clock_;
        sim = sim_;
        harvest = harvest_;
        seasons = seasons_;
        market = market_;
        lotId = lotId_;
        actors = actors_;
    }

    function _actor(uint256 seed) internal view returns (address) {
        return actors[seed % actors.length];
    }

    function claim(uint256 actorSeed, uint256 recipientSeed) external {
        address actor = _actor(actorSeed);
        bool expired = harvest.isExpired(lotId);
        vm.prank(actor);
        seasons.claim(lotId, _actor(recipientSeed));
        if (expired) mintsAfterExpiry++;
    }

    function list(uint256 actorSeed, uint256 amount, uint256 price) external {
        address actor = _actor(actorSeed);
        uint256 balance = harvest.balanceOf(actor, lotId);
        if (balance == 0) return;
        amount = bound(amount, 1, balance);
        price = bound(price, 1, 1e17);
        vm.prank(actor);
        market.list(CitrusMarketplace.AssetType.Harvest, lotId, amount, price, type(uint32).max);
    }

    function buy(uint256 actorSeed, uint256 listingSeed, uint256 amount) external {
        uint256 count = market.listingCount();
        if (count == 0) return;
        uint256 listingId = bound(listingSeed, 1, count);
        CitrusMarketplace.Listing memory l = market.getListing(listingId);
        if (!l.active) return;
        amount = bound(amount, 1, l.remaining);
        bool expired = harvest.isExpired(lotId);
        vm.prank(_actor(actorSeed));
        market.buy(listingId, amount, l.pricePerUnit, 0);
        if (expired) transfersAfterExpiry++;
    }

    function transfer(uint256 fromSeed, uint256 toSeed, uint256 amount) external {
        address from = _actor(fromSeed);
        uint256 balance = harvest.balanceOf(from, lotId);
        if (balance == 0) return;
        amount = bound(amount, 1, balance);
        bool expired = harvest.isExpired(lotId);
        vm.prank(from);
        harvest.safeTransferFrom(from, _actor(toSeed), lotId, amount, "");
        if (expired) transfersAfterExpiry++;
    }

    function burn(uint256 actorSeed, uint256 amount) external {
        address actor = _actor(actorSeed);
        uint256 balance = harvest.balanceOf(actor, lotId);
        if (balance == 0) return;
        amount = bound(amount, 1, balance);
        vm.prank(actor);
        harvest.burn(actor, lotId, amount);
        ghostBurned += amount;
    }

    function advanceClock(uint256 daysSeed) external {
        uint32 before = clock.today();
        clock.advanceTo(before + uint32(bound(daysSeed, 1, 10)));
        if (clock.today() < before) clockWentBack = true;
    }
}

contract CitrusInvariantTest is CitrusTestBase {
    CitrusHandler internal handler;
    uint256 internal seasonId;
    uint256 internal lotId;
    address[] internal actors;
    uint256 internal constant TOTAL_APPROVED = 40_000 + 60_000 + 55_555 + 73_470;

    function setUp() public override {
        super.setUp();
        actors.push(ayse);
        actors.push(mehmet);
        actors.push(buyer);
        actors.push(producer);

        // Four trees, one per actor, all harvested in week 14 so they share one lot.
        uint32[4] memory days_ = [uint32(99), 100, 101, 102];
        uint64[4] memory grams = [uint64(40_000), 60_000, 55_555, 73_470];
        uint256[] memory ids = new uint256[](4);
        for (uint256 i = 0; i < 4; ++i) {
            ids[i] = i + 1;
            _mintTree(actors[i], i + 1, WASHINGTON);
        }
        seasonId = _openSeason(WASHINGTON);
        _snapshot(seasonId, ids);
        for (uint256 i = 0; i < 4; ++i) {
            vm.prank(actors[i]);
            seasons.chooseHarvestDay(seasonId, i + 1, days_[i]);
        }
        _startHarvest(seasonId);
        _advanceTo(102);
        for (uint256 i = 0; i < 4; ++i) {
            uint256 reportId = _submit(seasonId, i + 1, grams[i]);
            _approve(reportId);
            lotId = seasons.getReport(reportId).lotId;
        }

        for (uint256 i = 0; i < actors.length; ++i) {
            vm.startPrank(actors[i]);
            sim.approve(address(market), type(uint256).max);
            harvest.setApprovalForAll(address(market), true);
            vm.stopPrank();
        }
        vm.prank(admin);
        sim.mint(producer, 10_000 * SIM, "genesis");

        handler = new CitrusHandler(clock, sim, harvest, seasons, market, lotId, actors);
        vm.prank(admin);
        clock.grantRole(CLOCK_KEEPER_ROLE, address(handler));

        targetContract(address(handler));
    }

    /// @dev Approved grams split exactly into claimed + still claimable (invariants 5-7).
    function invariant_ClaimAccountingCloses() public view {
        uint256 outstanding;
        for (uint256 i = 0; i < actors.length; ++i) {
            outstanding += seasons.claimable(lotId, actors[i]);
        }
        assertEq(seasons.lotApprovedGrams(lotId), TOTAL_APPROVED);
        assertEq(seasons.lotClaimedGrams(lotId) + outstanding, TOTAL_APPROVED);
    }

    /// @dev Tokens in circulation plus burned equal what was claimed; mint never exceeds approval.
    function invariant_SupplyMatchesClaims() public view {
        assertEq(harvest.totalSupply(lotId) + handler.ghostBurned(), seasons.lotClaimedGrams(lotId));
        assertLe(seasons.lotClaimedGrams(lotId), seasons.lotApprovedGrams(lotId));
    }

    /// @dev Trading moves SIM but never creates or traps it (invariants 10-11).
    function invariant_SimIsConserved() public view {
        uint256 sum = sim.balanceOf(treasury);
        for (uint256 i = 0; i < actors.length; ++i) {
            sum += sim.balanceOf(actors[i]);
        }
        assertEq(sum, sim.totalSupply());
        assertEq(sim.balanceOf(address(market)), 0);
        assertEq(harvest.balanceOf(address(market), lotId), 0);
    }

    /// @dev Expired lots cannot move or be minted (invariant 8).
    function invariant_NoActivityAfterExpiry() public view {
        assertEq(handler.transfersAfterExpiry(), 0);
        assertEq(handler.mintsAfterExpiry(), 0);
    }

    /// @dev SimClock never goes backwards (invariant 14).
    function invariant_ClockMonotonic() public view {
        assertFalse(handler.clockWentBack());
    }
}
