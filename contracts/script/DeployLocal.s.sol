// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console} from "forge-std/Script.sol";
import {SimClock} from "../src/SimClock.sol";
import {MockSIM} from "../src/MockSIM.sol";
import {CitrusTreeNFT} from "../src/CitrusTreeNFT.sol";
import {CitrusHarvestToken} from "../src/CitrusHarvestToken.sol";
import {CitrusSeasonManager} from "../src/CitrusSeasonManager.sol";
import {CitrusMarketplace} from "../src/CitrusMarketplace.sol";

/// @notice Deploys and seeds Citrus on a local Anvil node and writes addresses to deployments/31337.json.
///
/// Accounts come from Anvil's public test mnemonic:
///   0 admin, 1 producer, 2 auditor, 3 treasury, 4 ayse, 5 mehmet, 6 buyer
contract DeployLocal is Script {
    string internal constant ANVIL_MNEMONIC = "test test test test test test test test test test test junk";
    string internal constant DEPLOYMENTS_DIR = "./deployments";
    string internal constant DEFAULT_DEPLOYMENTS_FILE = "./deployments/31337.json";

    uint16 internal constant WASHINGTON = 1;
    uint16 internal constant FEE_BPS = 100; // 1%
    uint256 internal constant GENESIS_SIM = 10_000 ether;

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

        vm.startBroadcast(adminKey);

        SimClock clock = new SimClock(admin);
        MockSIM sim = new MockSIM(admin);
        CitrusTreeNFT trees = new CitrusTreeNFT(admin, "http://localhost:8000/metadata/v1/trees/");
        CitrusHarvestToken harvest =
            new CitrusHarvestToken(admin, clock, "http://localhost:8000/metadata/v1/lots/{id}.json");
        CitrusSeasonManager seasons = new CitrusSeasonManager(admin, clock, trees, harvest);
        CitrusMarketplace market = new CitrusMarketplace(admin, sim, trees, harvest, treasury, FEE_BPS);

        trees.grantRole(trees.SEASON_MANAGER_ROLE(), address(seasons));
        harvest.grantRole(harvest.LOT_MANAGER_ROLE(), address(seasons));
        harvest.grantRole(harvest.MINTER_ROLE(), address(seasons));
        seasons.grantRole(seasons.PRODUCER_ROLE(), producer);
        seasons.grantRole(seasons.AUDITOR_ROLE(), auditor);

        // Seed: the M1 vertical slice starts from a single tree owned by the producer.
        trees.mint(producer, 1, WASHINGTON);
        sim.mint(ayse, GENESIS_SIM, "genesis");
        sim.mint(mehmet, GENESIS_SIM, "genesis");
        sim.mint(buyer, GENESIS_SIM, "genesis");

        vm.stopBroadcast();

        string memory obj = "deployment";
        vm.serializeUint(obj, "chainId", block.chainid);
        vm.serializeUint(obj, "startBlock", startBlock);
        vm.serializeAddress(obj, "SimClock", address(clock));
        vm.serializeAddress(obj, "MockSIM", address(sim));
        vm.serializeAddress(obj, "CitrusTreeNFT", address(trees));
        vm.serializeAddress(obj, "CitrusHarvestToken", address(harvest));
        vm.serializeAddress(obj, "CitrusSeasonManager", address(seasons));
        string memory json = vm.serializeAddress(obj, "CitrusMarketplace", address(market));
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
