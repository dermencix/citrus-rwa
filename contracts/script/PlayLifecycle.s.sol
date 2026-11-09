// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console} from "forge-std/Script.sol";
import {SimClock} from "../src/SimClock.sol";
import {MockSIM} from "../src/MockSIM.sol";
import {CitrusTreeNFT} from "../src/CitrusTreeNFT.sol";
import {CitrusHarvestToken} from "../src/CitrusHarvestToken.sol";
import {CitrusSeasonManager} from "../src/CitrusSeasonManager.sol";
import {CitrusMarketplace} from "../src/CitrusMarketplace.sol";

/// @notice Plays the M1 vertical slice (design doc §5) as real transactions on Anvil, so the
///         backend indexer has a full lifecycle to project. Run once on a fresh DeployLocal.
///         Same numbers as test/Lifecycle.t.sol.
contract PlayLifecycle is Script {
    string internal constant ANVIL_MNEMONIC = "test test test test test test test test test test test junk";
    string internal constant DEFAULT_DEPLOYMENTS_FILE = "./deployments/31337.json";

    uint256 internal constant TREE_ID = 1;
    uint16 internal constant WASHINGTON = 1;
    uint256 internal constant TREE_PRICE = 1_200 ether;
    uint64 internal constant HARVEST_GRAMS = 73_470;
    uint256 internal constant SOLD_GRAMS = 30_000;
    uint256 internal constant PRICE_PER_GRAM = 25e15; // 25 SIM/kg
    uint32 internal constant PLAN_DEADLINE = 80;
    uint32 internal constant HARVEST_DAY = 100;

    error NotAnvil(uint256 chainId);

    SimClock internal clock;
    MockSIM internal sim;
    CitrusTreeNFT internal trees;
    CitrusHarvestToken internal harvest;
    CitrusSeasonManager internal seasons;
    CitrusMarketplace internal market;

    uint256 internal adminKey;
    uint256 internal producerKey;
    uint256 internal auditorKey;
    uint256 internal ayseKey;
    uint256 internal buyerKey;

    function run() external {
        if (block.chainid != 31337) revert NotAnvil(block.chainid);
        _load();

        address producer = vm.addr(producerKey);
        address ayse = vm.addr(ayseKey);

        // Ayşe buys TREE-0001 from the producer.
        vm.startBroadcast(producerKey);
        trees.setApprovalForAll(address(market), true);
        uint256 treeListing =
            market.list(CitrusMarketplace.AssetType.Tree, TREE_ID, 1, TREE_PRICE, type(uint32).max);
        vm.stopBroadcast();

        vm.startBroadcast(ayseKey);
        sim.approve(address(market), type(uint256).max);
        market.buy(treeListing, 1, TREE_PRICE, 0);
        vm.stopBroadcast();

        // Season opens and the snapshot makes Ayşe the 2026/27 beneficiary.
        vm.startBroadcast(adminKey);
        uint256 seasonId = seasons.openSeason(_seasonConfig(producer));
        seasons.beginSnapshot(seasonId);
        uint256[] memory ids = new uint256[](1);
        ids[0] = TREE_ID;
        seasons.snapshotBatch(seasonId, ids);
        seasons.finalizeSnapshot(seasonId);
        vm.stopBroadcast();

        vm.broadcast(ayseKey);
        seasons.chooseHarvestDay(seasonId, TREE_ID, HARVEST_DAY);

        vm.startBroadcast(adminKey);
        clock.advanceTo(PLAN_DEADLINE + 1);
        seasons.startHarvest(seasonId);
        clock.advanceTo(HARVEST_DAY);
        vm.stopBroadcast();

        // Producer reports, a different auditor approves.
        vm.broadcast(producerKey);
        uint256 reportId = seasons.submitReport(
            seasonId, TREE_ID, HARVEST_GRAMS, 1, keccak256("TREE-0001 2026/27 weighing slip")
        );
        vm.broadcast(auditorKey);
        seasons.approveReport(reportId);
        vm.broadcast(adminKey);
        seasons.finalizeSeason(seasonId);

        uint256 lotId = seasons.getReport(reportId).lotId;
        vm.broadcast(producerKey);
        seasons.claim(lotId, producer);

        // Ayşe claims and sells 30 kg at 25 SIM/kg.
        vm.startBroadcast(ayseKey);
        seasons.claim(lotId, ayse);
        harvest.setApprovalForAll(address(market), true);
        uint256 lotListing = market.list(
            CitrusMarketplace.AssetType.Harvest, lotId, SOLD_GRAMS, PRICE_PER_GRAM, type(uint32).max
        );
        vm.stopBroadcast();

        vm.startBroadcast(buyerKey);
        sim.approve(address(market), type(uint256).max);
        market.buy(lotListing, SOLD_GRAMS, PRICE_PER_GRAM, 0);
        vm.stopBroadcast();

        console.log("Lifecycle played. season", seasonId);
        console.log("lot", lotId);
    }

    function _load() internal {
        string memory path = vm.envOr("DEPLOYMENTS_FILE", string(DEFAULT_DEPLOYMENTS_FILE));
        string memory json = vm.readFile(path);
        clock = SimClock(vm.parseJsonAddress(json, ".SimClock"));
        sim = MockSIM(vm.parseJsonAddress(json, ".MockSIM"));
        trees = CitrusTreeNFT(vm.parseJsonAddress(json, ".CitrusTreeNFT"));
        harvest = CitrusHarvestToken(vm.parseJsonAddress(json, ".CitrusHarvestToken"));
        seasons = CitrusSeasonManager(vm.parseJsonAddress(json, ".CitrusSeasonManager"));
        market = CitrusMarketplace(vm.parseJsonAddress(json, ".CitrusMarketplace"));

        // Same account order as DeployLocal.
        adminKey = vm.deriveKey(ANVIL_MNEMONIC, 0);
        producerKey = vm.deriveKey(ANVIL_MNEMONIC, 1);
        auditorKey = vm.deriveKey(ANVIL_MNEMONIC, 2);
        ayseKey = vm.deriveKey(ANVIL_MNEMONIC, 4);
        buyerKey = vm.deriveKey(ANVIL_MNEMONIC, 6);
    }

    function _seasonConfig(address producer) internal pure returns (CitrusSeasonManager.SeasonConfig memory) {
        return CitrusSeasonManager.SeasonConfig({
            cropId: WASHINGTON,
            marketingYear: 2026,
            locationId: 7,
            producer: producer,
            windowStartDay: 90,
            windowEndDay: 120,
            planDeadlineDay: PLAN_DEADLINE,
            dailyCapacity: 2,
            shelfLifeDays: 30,
            storageClass: 1,
            agreement: CitrusSeasonManager.ProducerAgreement({
                kind: CitrusSeasonManager.AgreementKind.HarvestShare,
                beneficiaryShareBps: 7_000,
                fixedFeeWei: 0
            })
        });
    }
}
