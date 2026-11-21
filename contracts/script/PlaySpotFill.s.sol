// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console} from "forge-std/Script.sol";
import {MockSIM} from "../src/MockSIM.sol";
import {CitrusHarvestToken} from "../src/CitrusHarvestToken.sol";
import {CitrusSpotSettlement} from "../src/CitrusSpotSettlement.sol";

/// @notice Plays a few spot exchange events (M7.2) after PlayLifecycle, so the indexer, `verify` and
///         rebuild see every event of CitrusSpotSettlement: Ayşe's ask (maker) fills against Mehmet's
///         bid (taker), a second fill with a forged signature fails, Ayşe cancels another ask and
///         Mehmet bumps his epoch. Orders are signed with the Anvil test mnemonic keys; the operator
///         (account 18) settles. Run once, right after PlayLifecycle.
contract PlaySpotFill is Script {
    string internal constant ANVIL_MNEMONIC = "test test test test test test test test test test test junk";
    string internal constant DEFAULT_DEPLOYMENTS_FILE = "./deployments/31337.json";
    uint256 internal constant LOT_ID = 1; // PlayLifecycle's lot
    uint256 internal constant GRAMS = 10_000;
    uint256 internal constant ASK = 26e15; // 26 SIM/kg
    uint256 internal constant BID = 265e14; // 26.5 SIM/kg

    error NotAnvil(uint256 chainId);

    CitrusSpotSettlement internal spot;
    uint256 internal ayseKey;
    uint256 internal mehmetKey;

    function run() external {
        if (block.chainid != 31337) revert NotAnvil(block.chainid);
        string memory path = vm.envOr("DEPLOYMENTS_FILE", string(DEFAULT_DEPLOYMENTS_FILE));
        string memory json = vm.readFile(path);
        MockSIM sim = MockSIM(vm.parseJsonAddress(json, ".MockSIM"));
        CitrusHarvestToken harvest = CitrusHarvestToken(vm.parseJsonAddress(json, ".CitrusHarvestToken"));
        spot = CitrusSpotSettlement(vm.parseJsonAddress(json, ".CitrusSpotSettlement"));
        ayseKey = vm.deriveKey(ANVIL_MNEMONIC, 4);
        mehmetKey = vm.deriveKey(ANVIL_MNEMONIC, 5);
        uint256 settlerKey = vm.deriveKey(ANVIL_MNEMONIC, 18);
        address ayse = vm.addr(ayseKey);
        address mehmet = vm.addr(mehmetKey);

        vm.broadcast(ayseKey);
        harvest.setApprovalForAll(address(spot), true);
        vm.broadcast(mehmetKey);
        sim.approve(address(spot), type(uint256).max);

        CitrusSpotSettlement.Fill[] memory fills = new CitrusSpotSettlement.Fill[](2);
        fills[0] = _fill(_order(ayse, 1, ASK, 1), ayseKey, _order(mehmet, 0, BID, 2), mehmetKey);
        // Mehmet's second bid "signed" by Ayşe: fails alone with InvalidSignature.
        fills[1] = _fill(_order(ayse, 1, ASK, 3), ayseKey, _order(mehmet, 0, BID, 4), ayseKey);
        vm.broadcast(settlerKey);
        bool[] memory settled = spot.settle(fills);

        CitrusSpotSettlement.Order memory unfilled = _order(ayse, 1, ASK, 5);
        vm.broadcast(ayseKey);
        spot.cancel(unfilled);
        vm.broadcast(mehmetKey);
        spot.incrementEpoch();

        console.log("Spot fills played. settled", settled[0], "forged", settled[1]);
    }

    function _order(address trader, uint8 side, uint256 price, uint256 salt)
        internal
        view
        returns (CitrusSpotSettlement.Order memory)
    {
        return CitrusSpotSettlement.Order({
            trader: trader,
            side: side,
            lotId: LOT_ID,
            amount: GRAMS,
            pricePerGram: price,
            validUntilDay: type(uint32).max,
            epoch: spot.epoch(trader),
            salt: salt,
            postOnly: side == 1
        });
    }

    function _fill(
        CitrusSpotSettlement.Order memory maker,
        uint256 makerKey,
        CitrusSpotSettlement.Order memory taker,
        uint256 takerKey
    ) internal view returns (CitrusSpotSettlement.Fill memory) {
        return CitrusSpotSettlement.Fill({
            maker: maker,
            makerSignature: _sign(maker, makerKey),
            taker: taker,
            takerSignature: _sign(taker, takerKey),
            amount: GRAMS
        });
    }

    function _sign(CitrusSpotSettlement.Order memory o, uint256 key) internal view returns (bytes memory) {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(key, spot.hashOrder(o));
        return abi.encodePacked(r, s, v);
    }
}
