// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {CitrusTestBase} from "./utils/CitrusTestBase.sol";
import {CitrusSeasonManager} from "../src/CitrusSeasonManager.sol";
import {CitrusMarketplace} from "../src/CitrusMarketplace.sol";
import {LotStatus} from "../src/interfaces/ICitrusHarvestToken.sol";

/// @notice M1 vertical slice (design doc §5): one tree from mint to the sale of its harvest.
contract LifecycleTest is CitrusTestBase {
    uint256 internal constant TREE_ID = 42;
    uint256 internal constant TREE_PRICE = 1_200 * SIM;
    uint64 internal constant HARVEST_GRAMS = 73_470;
    uint256 internal constant PRICE_PER_GRAM = 25e15; // 25 SIM/kg
    uint32 internal constant HARVEST_DAY = 100;

    function test_FullLifecycle_SingleTree() public {
        // 1. Orchard setup: the tree NFT is minted to the producer.
        _mintTree(producer, TREE_ID, WASHINGTON);

        // 2. Ayşe buys TREE-0042 for 1,200 SIM; NFT and SIM swap atomically.
        vm.startPrank(producer);
        trees.setApprovalForAll(address(market), true);
        uint256 treeListing =
            market.list(CitrusMarketplace.AssetType.Tree, TREE_ID, 1, TREE_PRICE, type(uint32).max);
        vm.stopPrank();

        vm.startPrank(ayse);
        sim.approve(address(market), type(uint256).max);
        market.buy(treeListing, 1, TREE_PRICE, 0);
        vm.stopPrank();
        assertEq(trees.ownerOf(TREE_ID), ayse);
        assertEq(sim.balanceOf(producer), 1_188 * SIM);

        // 3. Season opens with a 70/30 harvest-share agreement.
        uint256 seasonId = _openSeason(WASHINGTON);

        // 4. Snapshot: freeze -> record -> unfreeze. Ayşe is the 2026/27 beneficiary.
        _snapshot(seasonId, _ids(TREE_ID));
        assertEq(seasons.getTreeSeason(seasonId, TREE_ID).beneficiary, ayse);

        // Selling the NFT afterwards does not move this season's right.
        vm.startPrank(ayse);
        trees.transferFrom(ayse, mehmet, TREE_ID);
        vm.stopPrank();
        assertEq(seasons.getTreeSeason(seasonId, TREE_ID).beneficiary, ayse);

        // 5. Ayşe (not the new owner) picks the harvest day.
        vm.prank(mehmet);
        vm.expectRevert(abi.encodeWithSelector(CitrusSeasonManager.NotBeneficiary.selector, mehmet, ayse));
        seasons.chooseHarvestDay(seasonId, TREE_ID, HARVEST_DAY);
        vm.prank(ayse);
        seasons.chooseHarvestDay(seasonId, TREE_ID, HARVEST_DAY);

        _startHarvest(seasonId);
        _advanceTo(HARVEST_DAY);

        // 6-7. Simulated result: producer reports, a different auditor approves.
        uint256 reportId = _submit(seasonId, TREE_ID, HARVEST_GRAMS);
        _approve(reportId);
        uint256 lotId = seasons.getReport(reportId).lotId;
        assertEq(seasons.claimable(lotId, ayse), 51_429);
        assertEq(seasons.claimable(lotId, producer), 22_041);

        vm.prank(admin);
        seasons.finalizeSeason(seasonId);

        // 8. Claim: tokens are minted only now, to the address Ayşe chooses.
        vm.prank(ayse);
        seasons.claim(lotId, ayse);
        vm.prank(producer);
        seasons.claim(lotId, producer);
        assertEq(harvest.balanceOf(ayse, lotId), 51_429);
        assertEq(harvest.totalSupply(lotId), HARVEST_GRAMS);
        assertEq(uint256(harvest.lotStatus(lotId)), uint256(LotStatus.Active));

        // 9. Ayşe sells 30 kg at 25 SIM/kg to the buyer.
        vm.startPrank(ayse);
        harvest.setApprovalForAll(address(market), true);
        uint256 lotListing =
            market.list(CitrusMarketplace.AssetType.Harvest, lotId, 30_000, PRICE_PER_GRAM, type(uint32).max);
        vm.stopPrank();

        uint256 ayseSimBefore = sim.balanceOf(ayse);
        uint256 treasuryBefore = sim.balanceOf(treasury);
        vm.startPrank(buyer);
        sim.approve(address(market), type(uint256).max);
        market.buy(lotListing, 30_000, PRICE_PER_GRAM, 0);
        vm.stopPrank();

        assertEq(harvest.balanceOf(buyer, lotId), 30_000);
        assertEq(harvest.balanceOf(ayse, lotId), 21_429);
        assertEq(sim.balanceOf(ayse) - ayseSimBefore, 742.5 ether); // 750 SIM - 1% fee
        assertEq(sim.balanceOf(treasury) - treasuryBefore, 7.5 ether);

        // Accounting closes: everything approved was claimed, nothing left in contracts.
        assertEq(seasons.lotClaimedGrams(lotId), seasons.lotApprovedGrams(lotId));
        assertEq(sim.balanceOf(address(market)), 0);
        assertEq(
            uint256(seasons.getSeason(seasonId).state), uint256(CitrusSeasonManager.SeasonState.Finalized)
        );
    }
}
