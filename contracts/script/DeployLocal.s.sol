// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console} from "forge-std/Script.sol";
import {SimClock} from "../src/SimClock.sol";
import {MockSIM} from "../src/MockSIM.sol";
import {CitrusTreeNFT} from "../src/CitrusTreeNFT.sol";
import {CitrusHarvestToken} from "../src/CitrusHarvestToken.sol";
import {CitrusSeasonManager} from "../src/CitrusSeasonManager.sol";
import {CitrusMarketplace} from "../src/CitrusMarketplace.sol";
import {HalBuyer} from "../src/HalBuyer.sol";
import {CitrusPriceFeed} from "../src/CitrusPriceFeed.sol";
import {CitrusSpotSettlement} from "../src/CitrusSpotSettlement.sol";

/// @notice Deploys and seeds Citrus on a local Anvil node and writes addresses to deployments/31337.json.
///
/// Accounts come from Anvil's public test mnemonic:
///   0 admin, 1 producer, 2 auditor, 3 treasury, 4 ayse, 5 mehmet, 6 buyer,
///   7-16 scenario investors (citrus simulate), 17 price feeder (M5; signs feed reports),
///   18 exchange operator (M7; SETTLER_ROLE, settles matched spot orders)
contract DeployLocal is Script {
    string internal constant ANVIL_MNEMONIC = "test test test test test test test test test test test junk";
    string internal constant DEPLOYMENTS_DIR = "./deployments";
    string internal constant DEFAULT_DEPLOYMENTS_FILE = "./deployments/31337.json";

    uint16 internal constant WASHINGTON = 1;
    uint16 internal constant FEE_BPS = 100; // 1%
    uint256 internal constant GENESIS_SIM = 10_000 ether;
    uint32 internal constant FEED_HEARTBEAT_DAYS = 14;
    uint16 internal constant FEED_MAX_DEVIATION_BPS = 3_000; // 30% (ADR-0003)
    uint32 internal constant FEEDER_ACCOUNT = 17;
    uint32 internal constant SETTLER_ACCOUNT = 18;

    error NotAnvil(uint256 chainId);

    function run() external {
        if (block.chainid != 31337) revert NotAnvil(block.chainid);
        uint256 startBlock = block.number;

        uint256 adminKey = vm.deriveKey(ANVIL_MNEMONIC, 0);
        address admin = vm.addr(adminKey);
        address producer = _account(1);
        address auditor = _account(2);
        address treasury = _account(3);
        address ayse = _account(4);
        address mehmet = _account(5);
        address buyer = _account(6);
        address feeder = _account(FEEDER_ACCOUNT);
        address settler = _account(SETTLER_ACCOUNT);

        vm.startBroadcast(adminKey);

        SimClock clock = new SimClock(admin);
        MockSIM sim = new MockSIM(admin);
        CitrusTreeNFT trees = new CitrusTreeNFT(admin, "http://localhost:8000/metadata/v1/trees/");
        CitrusHarvestToken harvest =
            new CitrusHarvestToken(admin, clock, "http://localhost:8000/metadata/v1/lots/{id}.json");
        CitrusSeasonManager seasons = new CitrusSeasonManager(admin, clock, trees, harvest, sim);
        CitrusMarketplace market = new CitrusMarketplace(admin, clock, sim, trees, harvest, treasury, FEE_BPS);
        // Deployed last so the six addresses above stay the same as before the Hal existed.
        // It needs no roles on the harvest token: sellers approve it as an operator to burn.
        HalBuyer hal = new HalBuyer(admin, sim, harvest, clock);
        // M5: the Hal's reference prices can follow this signed feed (HalBuyer.syncFromFeed).
        CitrusPriceFeed feed = new CitrusPriceFeed(admin, clock, FEED_HEARTBEAT_DAYS, FEED_MAX_DEVIATION_BPS);
        // M7: deployed right after the feed and before any role grant, so the earlier addresses stay the
        // same and its own address does not depend on SEED.
        CitrusSpotSettlement spot = new CitrusSpotSettlement(admin, clock, sim, harvest, treasury, FEE_BPS);
        feed.grantRole(feed.FEEDER_ROLE(), feeder);
        hal.setPriceFeed(feed);
        spot.grantRole(spot.SETTLER_ROLE(), settler);

        trees.grantRole(trees.SEASON_MANAGER_ROLE(), address(seasons));
        harvest.grantRole(harvest.LOT_MANAGER_ROLE(), address(seasons));
        harvest.grantRole(harvest.MINTER_ROLE(), address(seasons));
        seasons.grantRole(seasons.PRODUCER_ROLE(), producer);
        seasons.grantRole(seasons.AUDITOR_ROLE(), auditor);

        // SEED=false leaves the chain empty for `citrus simulate`, which applies a scenario's genesis.
        if (vm.envOr("SEED", true)) {
            // The M1 vertical slice starts from a single tree owned by the producer.
            trees.mint(producer, 1, WASHINGTON);
            sim.mint(ayse, GENESIS_SIM, "genesis");
            sim.mint(mehmet, GENESIS_SIM, "genesis");
            sim.mint(buyer, GENESIS_SIM, "genesis");
        }

        vm.stopBroadcast();

        string memory obj = "deployment";
        vm.serializeUint(obj, "chainId", block.chainid);
        vm.serializeUint(obj, "startBlock", startBlock);
        vm.serializeAddress(obj, "SimClock", address(clock));
        vm.serializeAddress(obj, "MockSIM", address(sim));
        vm.serializeAddress(obj, "CitrusTreeNFT", address(trees));
        vm.serializeAddress(obj, "CitrusHarvestToken", address(harvest));
        vm.serializeAddress(obj, "CitrusSeasonManager", address(seasons));
        vm.serializeAddress(obj, "CitrusMarketplace", address(market));
        vm.serializeAddress(obj, "HalBuyer", address(hal));
        vm.serializeAddress(obj, "CitrusPriceFeed", address(feed));
        string memory json = vm.serializeAddress(obj, "CitrusSpotSettlement", address(spot));
        // Tests point this at another file under ./deployments so they don't clobber the dev deployment.
        string memory path = vm.envOr("DEPLOYMENTS_FILE", string(DEFAULT_DEPLOYMENTS_FILE));
        vm.createDir(DEPLOYMENTS_DIR, true);
        vm.writeJson(json, path);

        console.log("Citrus deployed. Addresses written to", path);
        console.log("CitrusSeasonManager:", address(seasons));
        console.log("CitrusMarketplace:  ", address(market));
    }

    function _account(uint32 index) internal pure returns (address) {
        return vm.addr(vm.deriveKey(ANVIL_MNEMONIC, index));
    }
}
