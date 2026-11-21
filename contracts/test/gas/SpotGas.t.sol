// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Vm} from "forge-std/Vm.sol";
import {SpotTestBase} from "../utils/SpotTestBase.sol";
import {CitrusSpotSettlement} from "../../src/CitrusSpotSettlement.sol";
import {CitrusMarketplace} from "../../src/CitrusMarketplace.sol";

/// @notice Gas of spot settlement (M7.2) for 1, 5, 10 and 50 fills per `settle`, of a failing fill, of
///         `cancel` and `incrementEpoch`, and of a fixed-price marketplace purchase for comparison.
///         Not a correctness test: values go to `snapshots/SpotGas.json` (committed). Totals add the
///         21,000 base fee and the calldata fee to the execution gas, as in `BatchGas`.
contract SpotGas is SpotTestBase {
    string internal constant GROUP = "SpotGas";
    uint256 internal constant BASE_FEE = 21_000;

    function _calldataGas(bytes memory data) internal pure returns (uint256 gas) {
        for (uint256 i = 0; i < data.length; ++i) {
            gas += data[i] == 0 ? 4 : 16;
        }
    }

    function _tx(address from, address to, bytes memory data) internal returns (uint256) {
        vm.prank(from);
        (bool ok, bytes memory ret) = to.call(data);
        if (!ok) {
            assembly {
                revert(add(ret, 32), mload(ret))
            }
        }
        Vm.Gas memory g = vm.lastCallGas();
        return g.gasTotalUsed + BASE_FEE + _calldataGas(data);
    }

    /// @dev `n` independent fills of 1 kg; every fill has its own pair of orders (the seller is the
    ///      maker, the bidder the taker).
    function _fills(uint256 n) internal view returns (CitrusSpotSettlement.Fill[] memory fills) {
        fills = new CitrusSpotSettlement.Fill[](n);
        for (uint256 i = 0; i < n; ++i) {
            fills[i] = _fill(
                _order(seller, SELL, 1_000, PRICE, 2 * i), _order(bidder, BUY, 1_000, PRICE, 2 * i + 1), 1_000
            );
        }
    }

    function test_Gas_Settle() public {
        uint256[4] memory sizes = [uint256(1), 5, 10, 50];
        for (uint256 k = 0; k < sizes.length; ++k) {
            uint256 n = sizes[k];
            CitrusSpotSettlement.Fill[] memory fills = _fills(n);
            uint256 state = vm.snapshotState();
            uint256 total = _tx(settler, address(spot), abi.encodeCall(spot.settle, (fills)));
            vm.revertToState(state);
            assertEq(harvest.balanceOf(bidder, lotId), 0, "state restored");
            string memory size = vm.toString(n);
            vm.snapshotValue(GROUP, string.concat("settle_", size, "_total"), total);
            vm.snapshotValue(GROUP, string.concat("settle_", size, "_per_fill"), total / n);
        }
    }

    function test_Gas_FailedFill() public {
        CitrusSpotSettlement.Fill[] memory fills = _fills(1);
        fills[0].takerSignature = fills[0].makerSignature;
        uint256 total = _tx(settler, address(spot), abi.encodeCall(spot.settle, (fills)));
        assertEq(spot.filled(spot.hashOrder(fills[0].maker)), 0);
        vm.snapshotValue(GROUP, "settle_failed_1_total", total);
    }

    function test_Gas_CancelAndEpoch() public {
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, 1_000, PRICE, 1);
        vm.snapshotValue(
            GROUP, "cancel_total", _tx(seller, address(spot), abi.encodeCall(spot.cancel, (ask)))
        );
        vm.snapshotValue(
            GROUP,
            "increment_epoch_total",
            _tx(seller, address(spot), abi.encodeCall(spot.incrementEpoch, ()))
        );
    }

    /// @dev For comparison: buying 1 kg from a fixed-price listing (the listing already exists).
    function test_Gas_MarketplaceBuy() public {
        vm.startPrank(seller);
        harvest.setApprovalForAll(address(market), true);
        uint256 listingId =
            market.list(CitrusMarketplace.AssetType.Harvest, lotId, 100_000, PRICE, type(uint32).max);
        vm.stopPrank();
        vm.prank(bidder);
        sim.approve(address(market), type(uint256).max);
        uint256 total = _tx(
            bidder, address(market), abi.encodeCall(market.buy, (listingId, uint256(1_000), PRICE, uint32(0)))
        );
        vm.snapshotValue(GROUP, "marketplace_buy_1_total", total);
    }
}
