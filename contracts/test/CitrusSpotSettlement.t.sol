// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ReentrancyGuardTransient} from "@openzeppelin/contracts/utils/ReentrancyGuardTransient.sol";
import {IERC1155Receiver} from "@openzeppelin/contracts/token/ERC1155/IERC1155Receiver.sol";
import {IERC1155Errors} from "@openzeppelin/contracts/interfaces/draft-IERC6093.sol";
import {SpotTestBase} from "./utils/SpotTestBase.sol";
import {CitrusSpotSettlement} from "../src/CitrusSpotSettlement.sol";
import {ISimClock} from "../src/interfaces/ISimClock.sol";
import {LotStatus} from "../src/interfaces/ICitrusHarvestToken.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {IERC1155} from "@openzeppelin/contracts/token/ERC1155/IERC1155.sol";

/// @dev Code etched onto a trader's address (as with an EIP-7702 delegation): it re-enters the
///      settlement from the ERC-1155 receive hook, through `settle` or straight into `settleOne`.
contract ReentrantReceiver is IERC1155Receiver {
    CitrusSpotSettlement internal immutable spot;
    bool internal immutable direct;

    constructor(CitrusSpotSettlement spot_, bool direct_) {
        spot = spot_;
        direct = direct_;
    }

    function onERC1155Received(address, address, uint256, uint256, bytes calldata) external returns (bytes4) {
        CitrusSpotSettlement.Fill[] memory fills = new CitrusSpotSettlement.Fill[](1);
        if (direct) spot.settleOne(fills[0], bytes32(0), bytes32(0));
        else spot.settle(fills);
        return this.onERC1155Received.selector;
    }

    function onERC1155BatchReceived(address, address, uint256[] calldata, uint256[] calldata, bytes calldata)
        external
        pure
        returns (bytes4)
    {
        return this.onERC1155BatchReceived.selector;
    }

    function supportsInterface(bytes4 interfaceId) external pure returns (bool) {
        return interfaceId == type(IERC1155Receiver).interfaceId;
    }
}

/// @dev Code etched onto a trader's address that accepts no ERC-1155 tokens.
contract RejectingReceiver {}

contract CitrusSpotSettlementTest is SpotTestBase {
    // ---------------------------------------------------------------------
    // Happy paths
    // ---------------------------------------------------------------------

    function test_Typehash_MatchesTheResearchNote() public view {
        assertEq(spot.ORDER_TYPEHASH(), 0x21aa0063e1522d008b1a596ff301a611aedb7c6cc4f499ea693300d770be8116);
    }

    function test_Settle_SellerTaker_FeeFromProceeds() public {
        CitrusSpotSettlement.Order memory bid = _order(bidder, BUY, 10_000, PRICE, 1);
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, 10_000, PRICE, 2);
        uint256 total = PRICE * 10_000;
        uint256 fee = total * FEE_BPS / 10_000;

        vm.expectEmit(address(spot));
        emit CitrusSpotSettlement.Settled(
            spot.hashOrder(bid), spot.hashOrder(ask), lotId, bidder, seller, BUY, 10_000, PRICE, fee
        );
        assertTrue(_settle(_fill(bid, ask, 10_000)));

        assertEq(sim.balanceOf(bidder), BIDDER_SIM - total, "buyer pays the trade value");
        assertEq(sim.balanceOf(seller), total - fee, "seller pays the taker fee");
        assertEq(sim.balanceOf(treasury), fee);
        assertEq(harvest.balanceOf(bidder, lotId), 10_000);
        assertEq(harvest.balanceOf(seller, lotId), SELLER_GRAMS - 10_000);
        assertEq(spot.filled(spot.hashOrder(bid)), 10_000);
        assertEq(spot.filled(spot.hashOrder(ask)), 10_000);
    }

    function test_Settle_BuyerTaker_FeeOnTopOfPayment() public {
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, 10_000, PRICE, 1);
        CitrusSpotSettlement.Order memory bid = _order(bidder, BUY, 10_000, PRICE, 2);
        uint256 total = PRICE * 10_000;
        uint256 fee = total * FEE_BPS / 10_000;

        assertTrue(_settle(_fill(ask, bid, 10_000)));

        assertEq(sim.balanceOf(bidder), BIDDER_SIM - total - fee, "buyer pays value + fee");
        assertEq(sim.balanceOf(seller), total, "seller gets the full value");
        assertEq(sim.balanceOf(treasury), fee);
    }

    function test_Settle_TradesAtMakerPrice_TakerKeepsImprovement() public {
        uint256 bidPrice = PRICE + 50 * TICK;
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, 2_000, PRICE, 1);
        CitrusSpotSettlement.Order memory bid = _order(bidder, BUY, 2_000, bidPrice, 2);
        assertTrue(_settle(_fill(ask, bid, 2_000)));
        assertEq(sim.balanceOf(seller), PRICE * 2_000, "maker's price");

        // Maker buy, taker sell below it: trade at the bid.
        CitrusSpotSettlement.Order memory bid2 = _order(bidder, BUY, 2_000, bidPrice, 3);
        CitrusSpotSettlement.Order memory ask2 = _order(seller, SELL, 2_000, PRICE, 4);
        uint256 before = sim.balanceOf(seller);
        assertTrue(_settle(_fill(bid2, ask2, 2_000)));
        uint256 total = bidPrice * 2_000;
        assertEq(sim.balanceOf(seller) - before, total - total * FEE_BPS / 10_000);
    }

    function test_Settle_PartialFillsAcrossCalls_SmallRemainderAllowed() public {
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, 2_500, PRICE, 1);
        assertTrue(_settle(_fill(ask, _order(bidder, BUY, 1_000, PRICE, 2), 1_000)));
        assertTrue(_settle(_fill(ask, _order(bidder, BUY, 1_000, PRICE, 3), 1_000)));
        // The remainder (500 g) is below the 1 kg minimum order but may still fill.
        assertTrue(_settle(_fill(ask, _order(bidder, BUY, 1_000, PRICE, 4), 500)));
        assertEq(spot.filled(spot.hashOrder(ask)), 2_500);
        assertEq(harvest.balanceOf(bidder, lotId), 2_500);
    }

    function test_Settle_OneFillFails_OthersSettle() public {
        CitrusSpotSettlement.Fill[] memory fills = new CitrusSpotSettlement.Fill[](3);
        fills[0] = _fill(_order(seller, SELL, 1_000, PRICE, 1), _order(bidder, BUY, 1_000, PRICE, 2), 1_000);
        fills[1] = _fill(_order(seller, SELL, 1_000, PRICE, 3), _order(bidder, BUY, 1_000, PRICE, 4), 1_000);
        fills[1].takerSignature = fills[0].takerSignature; // signed for another order
        fills[2] = _fill(_order(seller, SELL, 1_000, PRICE, 5), _order(bidder, BUY, 1_000, PRICE, 6), 1_000);

        vm.prank(settler);
        bool[] memory ok = spot.settle(fills);
        assertTrue(ok[0]);
        assertFalse(ok[1]);
        assertTrue(ok[2]);
        assertEq(harvest.balanceOf(bidder, lotId), 2_000);
        assertEq(spot.filled(spot.hashOrder(fills[1].maker)), 0, "failed fill rolled back");
    }

    function test_Settle_ReportsFailureWithReason() public {
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, 1_000, PRICE, 1);
        CitrusSpotSettlement.Order memory bid = _order(bidder, BUY, 1_000, PRICE, 2);
        CitrusSpotSettlement.Fill memory f = _fill(ask, bid, 1_000);
        f.makerSignature = _sign(ask, bidderKey);
        bytes32 askHash = spot.hashOrder(ask);

        vm.expectEmit(address(spot));
        emit CitrusSpotSettlement.FillFailed(
            askHash,
            spot.hashOrder(bid),
            lotId,
            abi.encodeWithSelector(CitrusSpotSettlement.InvalidSignature.selector, askHash)
        );
        assertFalse(_settle(f));
    }

    // ---------------------------------------------------------------------
    // Every rule fails only its fill, with a reason naming the culprit
    // ---------------------------------------------------------------------

    function _expectFail(CitrusSpotSettlement.Fill memory f, bytes memory reason) internal {
        uint256 sellerSim = sim.balanceOf(seller);
        uint256 bidderLot = harvest.balanceOf(bidder, lotId);
        vm.expectEmit(address(spot));
        emit CitrusSpotSettlement.FillFailed(
            spot.hashOrder(f.maker), spot.hashOrder(f.taker), f.maker.lotId, reason
        );
        assertFalse(_settle(f));
        assertEq(sim.balanceOf(seller), sellerSim, "no payment");
        assertEq(harvest.balanceOf(bidder, lotId), bidderLot, "no delivery");
    }

    function test_Fail_ZeroFillAmount() public {
        _expectFail(
            _fill(_order(seller, SELL, 1_000, PRICE, 1), _order(bidder, BUY, 1_000, PRICE, 2), 0),
            abi.encodeWithSelector(CitrusSpotSettlement.InvalidFillAmount.selector)
        );
    }

    function test_Fail_InvalidSide() public {
        CitrusSpotSettlement.Order memory bad = _order(bidder, 2, 1_000, PRICE, 2);
        _expectFail(
            _fill(_order(seller, SELL, 1_000, PRICE, 1), bad, 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.InvalidSide.selector, spot.hashOrder(bad))
        );
    }

    function test_Fail_PriceOffTickOrZero() public {
        CitrusSpotSettlement.Order memory offTick = _order(bidder, BUY, 1_000, PRICE + 1, 2);
        _expectFail(
            _fill(_order(seller, SELL, 1_000, PRICE, 1), offTick, 1_000),
            abi.encodeWithSelector(
                CitrusSpotSettlement.InvalidPriceTick.selector, spot.hashOrder(offTick), PRICE + 1
            )
        );
        CitrusSpotSettlement.Order memory zero = _order(seller, SELL, 1_000, 0, 3);
        _expectFail(
            _fill(zero, _order(bidder, BUY, 1_000, PRICE, 4), 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.InvalidPriceTick.selector, spot.hashOrder(zero), 0)
        );
    }

    function test_Fail_OrderBelowOneKilogram() public {
        CitrusSpotSettlement.Order memory small = _order(seller, SELL, 999, PRICE, 1);
        _expectFail(
            _fill(small, _order(bidder, BUY, 1_000, PRICE, 2), 999),
            abi.encodeWithSelector(CitrusSpotSettlement.OrderTooSmall.selector, spot.hashOrder(small), 999)
        );
    }

    function test_Fail_SameSide_LotMismatch_SelfTrade() public {
        _expectFail(
            _fill(_order(seller, SELL, 1_000, PRICE, 1), _order(bidder, SELL, 1_000, PRICE, 2), 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.SameSide.selector)
        );

        CitrusSpotSettlement.Order memory otherLot = _order(bidder, BUY, 1_000, PRICE, 3);
        otherLot.lotId = _newLot(LOT_EXPIRY + 1, seller, 1_000);
        _expectFail(
            _fill(_order(seller, SELL, 1_000, PRICE, 4), otherLot, 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.LotMismatch.selector)
        );

        vm.prank(admin);
        sim.mint(seller, 100 * SIM, "test");
        _expectFail(
            _fill(_order(seller, SELL, 1_000, PRICE, 5), _order(seller, BUY, 1_000, PRICE, 6), 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.SelfTrade.selector, seller)
        );
    }

    function test_Fail_PricesDoNotCross() public {
        _expectFail(
            _fill(_order(seller, SELL, 1_000, PRICE, 1), _order(bidder, BUY, 1_000, PRICE - TICK, 2), 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.PriceNotCrossed.selector, PRICE - TICK, PRICE)
        );
    }

    function test_Fail_PostOnlyTaker_ButPostOnlyMakerSettles() public {
        CitrusSpotSettlement.Order memory takerPost = _order(bidder, BUY, 1_000, PRICE, 2);
        takerPost.postOnly = true;
        _expectFail(
            _fill(_order(seller, SELL, 1_000, PRICE, 1), takerPost, 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.PostOnlyTaker.selector, spot.hashOrder(takerPost))
        );

        CitrusSpotSettlement.Order memory makerPost = _order(seller, SELL, 1_000, PRICE, 3);
        makerPost.postOnly = true;
        assertTrue(_settle(_fill(makerPost, _order(bidder, BUY, 1_000, PRICE, 4), 1_000)));
    }

    function test_Fail_BadSignature() public {
        CitrusSpotSettlement.Order memory bid = _order(bidder, BUY, 1_000, PRICE, 2);
        CitrusSpotSettlement.Fill memory f = _fill(_order(seller, SELL, 1_000, PRICE, 1), bid, 1_000);
        f.takerSignature = hex"1234";
        _expectFail(
            f, abi.encodeWithSelector(CitrusSpotSettlement.InvalidSignature.selector, spot.hashOrder(bid))
        );

        // A signed field changed after signing.
        f = _fill(_order(seller, SELL, 1_000, PRICE, 1), bid, 1_000);
        f.taker.amount = 2_000;
        _expectFail(
            f, abi.encodeWithSelector(CitrusSpotSettlement.InvalidSignature.selector, spot.hashOrder(f.taker))
        );
    }

    function test_Fail_SignatureForAnotherContractOrChain() public {
        CitrusSpotSettlement other = new CitrusSpotSettlement(admin, clock, sim, harvest, treasury, FEE_BPS);
        CitrusSpotSettlement.Order memory bid = _order(bidder, BUY, 1_000, PRICE, 2);
        CitrusSpotSettlement.Fill memory f = _fill(_order(seller, SELL, 1_000, PRICE, 1), bid, 1_000);
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(bidderKey, other.hashOrder(bid));
        f.takerSignature = abi.encodePacked(r, s, v);
        _expectFail(
            f, abi.encodeWithSelector(CitrusSpotSettlement.InvalidSignature.selector, spot.hashOrder(bid))
        );

        bytes32 here = spot.hashOrder(bid);
        vm.chainId(1);
        assertTrue(spot.hashOrder(bid) != here, "chain id is in the domain");
    }

    function test_Fail_CancelledOrder() public {
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, 1_000, PRICE, 1);
        vm.prank(seller);
        spot.cancel(ask);
        _expectFail(
            _fill(ask, _order(bidder, BUY, 1_000, PRICE, 2), 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.OrderWasCancelled.selector, spot.hashOrder(ask))
        );
    }

    function test_Fail_StaleEpoch_NewOrdersStillSettle() public {
        CitrusSpotSettlement.Order memory old = _order(bidder, BUY, 1_000, PRICE, 2);
        vm.prank(bidder);
        spot.incrementEpoch();
        _expectFail(
            _fill(_order(seller, SELL, 1_000, PRICE, 1), old, 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.StaleEpoch.selector, spot.hashOrder(old), 0, 1)
        );
        assertTrue(
            _settle(_fill(_order(seller, SELL, 1_000, PRICE, 3), _order(bidder, BUY, 1_000, PRICE, 4), 1_000))
        );
    }

    function test_Fail_FutureEpoch() public {
        CitrusSpotSettlement.Order memory future = _order(bidder, BUY, 1_000, PRICE, 2);
        future.epoch = 1;
        _expectFail(
            _fill(_order(seller, SELL, 1_000, PRICE, 1), future, 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.StaleEpoch.selector, spot.hashOrder(future), 1, 0)
        );
    }

    function test_Fail_OrderExpired_LastDayInclusive() public {
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, 2_000, PRICE, 1);
        ask.validUntilDay = 10;
        _advanceTo(10);
        assertTrue(_settle(_fill(ask, _order(bidder, BUY, 1_000, PRICE, 2), 1_000)), "valid on its last day");
        _advanceTo(11);
        _expectFail(
            _fill(ask, _order(bidder, BUY, 1_000, PRICE, 3), 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.OrderExpired.selector, spot.hashOrder(ask), 10, 11)
        );
    }

    function test_Fail_LotExpired_LastDayInclusive() public {
        _advanceTo(LOT_EXPIRY);
        assertTrue(
            _settle(_fill(_order(seller, SELL, 1_000, PRICE, 1), _order(bidder, BUY, 1_000, PRICE, 2), 1_000))
        );
        _advanceTo(LOT_EXPIRY + 1);
        _expectFail(
            _fill(_order(seller, SELL, 1_000, PRICE, 3), _order(bidder, BUY, 1_000, PRICE, 4), 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.LotNotActive.selector, lotId, LotStatus.Expired)
        );
    }

    function test_Fail_UnknownLot() public {
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, 1_000, PRICE, 1);
        CitrusSpotSettlement.Order memory bid = _order(bidder, BUY, 1_000, PRICE, 2);
        ask.lotId = 999;
        bid.lotId = 999;
        _expectFail(
            _fill(ask, bid, 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.LotNotActive.selector, 999, LotStatus.None)
        );
    }

    function test_Fail_Overfill_AndReplay() public {
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, 1_500, PRICE, 1);
        bytes32 askHash = spot.hashOrder(ask);
        _expectFail(
            _fill(ask, _order(bidder, BUY, 2_000, PRICE, 2), 2_000),
            abi.encodeWithSelector(CitrusSpotSettlement.Overfill.selector, askHash, 0, 2_000, 1_500)
        );

        CitrusSpotSettlement.Fill memory f = _fill(ask, _order(bidder, BUY, 3_000, PRICE, 3), 1_000);
        assertTrue(_settle(f));
        // The same signed fill again: only 500 g are left on the ask.
        _expectFail(
            f, abi.encodeWithSelector(CitrusSpotSettlement.Overfill.selector, askHash, 1_000, 1_000, 1_500)
        );

        // Replayed twice inside one call: the second copy fails.
        f.amount = 500;
        CitrusSpotSettlement.Fill[] memory fills = new CitrusSpotSettlement.Fill[](2);
        fills[0] = f;
        fills[1] = f;
        vm.prank(settler);
        bool[] memory ok = spot.settle(fills);
        assertTrue(ok[0]);
        assertFalse(ok[1]);
        assertEq(spot.filled(askHash), 1_500);
    }

    function test_Fail_SellerLacksLotsOrApproval() public {
        CitrusSpotSettlement.Order memory big = _order(seller, SELL, SELLER_GRAMS + 1, PRICE, 1);
        _expectFail(
            _fill(big, _order(bidder, BUY, SELLER_GRAMS + 1, PRICE, 2), SELLER_GRAMS + 1),
            abi.encodeWithSelector(CitrusSpotSettlement.InsufficientLotBalance.selector, spot.hashOrder(big))
        );

        vm.prank(seller);
        harvest.setApprovalForAll(address(spot), false);
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, 1_000, PRICE, 3);
        _expectFail(
            _fill(ask, _order(bidder, BUY, 1_000, PRICE, 4), 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.LotNotApproved.selector, spot.hashOrder(ask))
        );
    }

    function test_Fail_BuyerLacksSimOrAllowance() public {
        // Buyer taker: the fee is on top, so a balance of exactly the trade value is not enough.
        uint256 total = PRICE * 1_000;
        vm.prank(bidder);
        assertTrue(sim.transfer(admin, BIDDER_SIM - total));
        CitrusSpotSettlement.Order memory bid = _order(bidder, BUY, 1_000, PRICE, 2);
        _expectFail(
            _fill(_order(seller, SELL, 1_000, PRICE, 1), bid, 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.InsufficientSim.selector, spot.hashOrder(bid))
        );
        // As the maker the buyer pays no fee: the same balance settles.
        assertTrue(
            _settle(_fill(_order(bidder, BUY, 1_000, PRICE, 3), _order(seller, SELL, 1_000, PRICE, 4), 1_000))
        );

        vm.prank(admin);
        sim.mint(bidder, 100 * SIM, "test");
        vm.prank(bidder);
        sim.approve(address(spot), total);
        CitrusSpotSettlement.Order memory bid2 = _order(bidder, BUY, 1_000, PRICE, 6);
        _expectFail(
            _fill(_order(seller, SELL, 1_000, PRICE, 5), bid2, 1_000),
            abi.encodeWithSelector(CitrusSpotSettlement.SimNotApproved.selector, spot.hashOrder(bid2))
        );
    }

    // ---------------------------------------------------------------------
    // Receive hooks
    // ---------------------------------------------------------------------

    function _etchedBuyer(string memory name, bytes memory code) internal returns (address who, uint256 key) {
        (who, key) = makeAddrAndKey(name);
        keyOf[who] = key;
        vm.etch(who, code);
        vm.prank(admin);
        sim.mint(who, 1_000 * SIM, "test");
        vm.prank(who);
        sim.approve(address(spot), type(uint256).max);
    }

    function test_Hook_RejectingBuyerFailsOnlyItsFill() public {
        (address rejecter,) = _etchedBuyer("rejecter", address(new RejectingReceiver()).code);
        CitrusSpotSettlement.Fill[] memory fills = new CitrusSpotSettlement.Fill[](2);
        fills[0] = _fill(_order(seller, SELL, 1_000, PRICE, 1), _order(rejecter, BUY, 1_000, PRICE, 2), 1_000);
        fills[1] = _fill(_order(seller, SELL, 1_000, PRICE, 3), _order(bidder, BUY, 1_000, PRICE, 4), 1_000);

        vm.expectEmit(address(spot));
        emit CitrusSpotSettlement.FillFailed(
            spot.hashOrder(fills[0].maker),
            spot.hashOrder(fills[0].taker),
            lotId,
            abi.encodeWithSelector(IERC1155Errors.ERC1155InvalidReceiver.selector, rejecter)
        );
        vm.prank(settler);
        bool[] memory ok = spot.settle(fills);
        assertFalse(ok[0]);
        assertTrue(ok[1]);
        assertEq(sim.balanceOf(rejecter), 1_000 * SIM, "its payment rolled back");
    }

    function test_Hook_ReentryIntoSettleIsBlocked() public {
        (address attacker,) = _etchedBuyer("attacker", address(new ReentrantReceiver(spot, false)).code);
        vm.prank(admin);
        spot.grantRole(SETTLER_ROLE, attacker);
        CitrusSpotSettlement.Fill memory f =
            _fill(_order(seller, SELL, 1_000, PRICE, 1), _order(attacker, BUY, 1_000, PRICE, 2), 1_000);
        _expectFailFor(
            f, abi.encodeWithSelector(ReentrancyGuardTransient.ReentrancyGuardReentrantCall.selector)
        );
    }

    function test_Hook_DirectCallIntoSettleOneIsBlocked() public {
        (address attacker,) = _etchedBuyer("attacker", address(new ReentrantReceiver(spot, true)).code);
        CitrusSpotSettlement.Fill memory f =
            _fill(_order(seller, SELL, 1_000, PRICE, 1), _order(attacker, BUY, 1_000, PRICE, 2), 1_000);
        _expectFailFor(f, abi.encodeWithSelector(CitrusSpotSettlement.OnlySelf.selector));
    }

    function _expectFailFor(CitrusSpotSettlement.Fill memory f, bytes memory reason) internal {
        vm.expectEmit(address(spot));
        emit CitrusSpotSettlement.FillFailed(spot.hashOrder(f.maker), spot.hashOrder(f.taker), lotId, reason);
        assertFalse(_settle(f));
        assertEq(spot.filled(spot.hashOrder(f.maker)), 0);
    }

    // ---------------------------------------------------------------------
    // Cancel and epoch
    // ---------------------------------------------------------------------

    function test_Cancel_OnlyTraderOnce() public {
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, 1_000, PRICE, 1);
        bytes32 h = spot.hashOrder(ask);
        vm.prank(bidder);
        vm.expectRevert(abi.encodeWithSelector(CitrusSpotSettlement.NotTrader.selector, h));
        spot.cancel(ask);

        vm.expectEmit(address(spot));
        emit CitrusSpotSettlement.OrderCancelled(h, seller);
        vm.prank(seller);
        spot.cancel(ask);
        assertTrue(spot.cancelled(h));

        vm.prank(seller);
        vm.expectRevert(abi.encodeWithSelector(CitrusSpotSettlement.OrderWasCancelled.selector, h));
        spot.cancel(ask);
    }

    function test_Cancel_AfterPartialFillStopsTheRest() public {
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, 2_000, PRICE, 1);
        assertTrue(_settle(_fill(ask, _order(bidder, BUY, 1_000, PRICE, 2), 1_000)));
        vm.prank(seller);
        spot.cancel(ask);
        assertFalse(_settle(_fill(ask, _order(bidder, BUY, 1_000, PRICE, 3), 1_000)));
        assertEq(spot.filled(spot.hashOrder(ask)), 1_000);
    }

    function test_IncrementEpoch_EmitsAndCounts() public {
        vm.expectEmit(address(spot));
        emit CitrusSpotSettlement.EpochIncremented(seller, 1);
        vm.prank(seller);
        spot.incrementEpoch();
        assertEq(spot.epoch(seller), 1);
        assertEq(spot.epoch(bidder), 0);
    }

    // ---------------------------------------------------------------------
    // Batch shape and access
    // ---------------------------------------------------------------------

    function test_Settle_RejectsEmptyAndOversizedBatches() public {
        vm.prank(settler);
        vm.expectRevert(CitrusSpotSettlement.EmptyBatch.selector);
        spot.settle(new CitrusSpotSettlement.Fill[](0));

        vm.prank(settler);
        vm.expectRevert(abi.encodeWithSelector(CitrusSpotSettlement.BatchTooLarge.selector, 51));
        spot.settle(new CitrusSpotSettlement.Fill[](51));
    }

    function test_SettleOne_OnlyFromItself() public {
        CitrusSpotSettlement.Fill memory f =
            _fill(_order(seller, SELL, 1_000, PRICE, 1), _order(bidder, BUY, 1_000, PRICE, 2), 1_000);
        bytes32 makerHash = spot.hashOrder(f.maker);
        bytes32 takerHash = spot.hashOrder(f.taker);
        vm.prank(settler);
        vm.expectRevert(CitrusSpotSettlement.OnlySelf.selector);
        spot.settleOne(f, makerHash, takerHash);
    }

    function test_Unauthorized_SettleAndAdmin() public {
        CitrusSpotSettlement.Fill memory f =
            _fill(_order(seller, SELL, 1_000, PRICE, 1), _order(bidder, BUY, 1_000, PRICE, 2), 1_000);
        _expectUnauthorized(bidder, SETTLER_ROLE);
        vm.prank(bidder);
        spot.settle(_one(f));

        _expectUnauthorized(admin, SETTLER_ROLE);
        vm.prank(admin);
        spot.settle(_one(f));

        _expectUnauthorized(settler, DEFAULT_ADMIN_ROLE);
        vm.prank(settler);
        spot.setFeeBps(0);

        _expectUnauthorized(settler, DEFAULT_ADMIN_ROLE);
        vm.prank(settler);
        spot.setTreasury(settler);
    }

    function test_Admin_FeeCappedAndTreasuryNonZero() public {
        vm.startPrank(admin);
        vm.expectRevert(abi.encodeWithSelector(CitrusSpotSettlement.InvalidFee.selector, 1_001));
        spot.setFeeBps(1_001);
        vm.expectEmit(address(spot));
        emit CitrusSpotSettlement.FeeSet(0);
        spot.setFeeBps(0);
        vm.expectRevert(CitrusSpotSettlement.ZeroAddress.selector);
        spot.setTreasury(address(0));
        vm.expectEmit(address(spot));
        emit CitrusSpotSettlement.TreasurySet(ayse);
        spot.setTreasury(ayse);
        vm.stopPrank();

        assertTrue(
            _settle(_fill(_order(seller, SELL, 1_000, PRICE, 1), _order(bidder, BUY, 1_000, PRICE, 2), 1_000))
        );
        assertEq(sim.balanceOf(ayse), 10_000 * SIM, "zero fee: nothing to the treasury");
    }

    function test_Constructor_EmitsTheStartingFee() public {
        vm.expectEmit();
        emit CitrusSpotSettlement.FeeSet(250);
        CitrusSpotSettlement other = new CitrusSpotSettlement(admin, clock, sim, harvest, treasury, 250);
        assertEq(other.feeBps(), 250);
    }

    function test_Constructor_RejectsZeroAddressesAndHighFee() public {
        vm.expectRevert(CitrusSpotSettlement.ZeroAddress.selector);
        new CitrusSpotSettlement(admin, clock, sim, harvest, address(0), FEE_BPS);
        vm.expectRevert(CitrusSpotSettlement.ZeroAddress.selector);
        new CitrusSpotSettlement(admin, ISimClock(address(0)), sim, harvest, treasury, FEE_BPS);
        vm.expectRevert(CitrusSpotSettlement.ZeroAddress.selector);
        new CitrusSpotSettlement(admin, clock, IERC20(address(0)), harvest, treasury, FEE_BPS);
        vm.expectRevert(CitrusSpotSettlement.ZeroAddress.selector);
        new CitrusSpotSettlement(admin, clock, sim, IERC1155(address(0)), treasury, FEE_BPS);
        vm.expectRevert(abi.encodeWithSelector(CitrusSpotSettlement.InvalidFee.selector, 1_001));
        new CitrusSpotSettlement(admin, clock, sim, harvest, treasury, 1_001);
    }

    // ---------------------------------------------------------------------
    // Fuzz
    // ---------------------------------------------------------------------

    /// @dev #21: buyer pays exactly seller proceeds + fee, grams move one to one, nothing stays here.
    function testFuzz_Settle_ConservesPayment(uint256 grams, uint256 ticks, uint16 feeBps, bool takerBuys)
        public
    {
        grams = bound(grams, 1_000, SELLER_GRAMS);
        ticks = bound(ticks, 1, 100_000); // up to 1,000 SIM/kg
        feeBps = uint16(bound(feeBps, 0, 1_000));
        uint256 price = ticks * TICK;
        vm.prank(admin);
        spot.setFeeBps(feeBps);

        CitrusSpotSettlement.Order memory bid = _order(bidder, BUY, grams, price, 1);
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, grams, price, 2);
        uint256 buyerBefore = sim.balanceOf(bidder);
        assertTrue(_settle(takerBuys ? _fill(ask, bid, grams) : _fill(bid, ask, grams)));

        uint256 paid = buyerBefore - sim.balanceOf(bidder);
        uint256 received = sim.balanceOf(seller);
        uint256 fee = sim.balanceOf(treasury);
        uint256 total = price * grams;
        assertEq(paid, received + fee, "conservation");
        assertEq(fee, total * feeBps / 10_000, "floor fee");
        assertEq(fee * 10_000, total * feeBps, "on-tick prices: the fee is exact");
        assertEq(takerBuys ? paid - fee : received + fee, total);
        assertEq(harvest.balanceOf(bidder, lotId) + harvest.balanceOf(seller, lotId), SELLER_GRAMS);
        assertEq(harvest.balanceOf(bidder, lotId), grams);
        assertEq(sim.balanceOf(address(spot)), 0);
        assertEq(harvest.balanceOf(address(spot), lotId), 0);
    }

    /// @dev Splitting a fill into parts gives the same balances and fees as one fill.
    function testFuzz_Settle_SplittingChangesNothing(
        uint256 grams,
        uint256 ticks,
        uint8 parts,
        bool takerBuys
    ) public {
        grams = bound(grams, 1_000, 100_000);
        ticks = bound(ticks, 1, 100_000);
        parts = uint8(bound(parts, 2, 10));
        uint256 price = ticks * TICK;
        CitrusSpotSettlement.Order memory bid = _order(bidder, BUY, grams, price, 1);
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, grams, price, 2);
        CitrusSpotSettlement.Fill memory f = takerBuys ? _fill(ask, bid, grams) : _fill(bid, ask, grams);

        uint256 snap = vm.snapshotState();
        assertTrue(_settle(f));
        uint256 buyerOne = sim.balanceOf(bidder);
        uint256 sellerOne = sim.balanceOf(seller);
        uint256 feeOne = sim.balanceOf(treasury);
        vm.revertToState(snap);

        uint256 left = grams;
        for (uint256 i = 0; i < parts; ++i) {
            f.amount = i == parts - 1 ? left : grams / parts;
            left -= f.amount;
            if (f.amount > 0) assertTrue(_settle(f));
        }
        assertEq(sim.balanceOf(bidder), buyerOne);
        assertEq(sim.balanceOf(seller), sellerOne);
        assertEq(sim.balanceOf(treasury), feeOne);
    }

    /// @dev #20: the trade price lies within both limits; uncrossed limits never settle.
    function testFuzz_Settle_PriceWithinLimits(uint256 buyTicks, uint256 sellTicks, bool makerBuys) public {
        uint256 buyPrice = bound(buyTicks, 1, 10_000) * TICK;
        uint256 sellPrice = bound(sellTicks, 1, 10_000) * TICK;
        CitrusSpotSettlement.Order memory bid = _order(bidder, BUY, 1_000, buyPrice, 1);
        CitrusSpotSettlement.Order memory ask = _order(seller, SELL, 1_000, sellPrice, 2);
        bool ok = _settle(makerBuys ? _fill(bid, ask, 1_000) : _fill(ask, bid, 1_000));
        assertEq(ok, buyPrice >= sellPrice);
        if (ok) {
            uint256 total = (makerBuys ? buyPrice : sellPrice) * 1_000;
            uint256 fee = total * FEE_BPS / 10_000;
            uint256 received = sim.balanceOf(seller);
            assertEq(received, makerBuys ? total - fee : total);
            assertGe(total, sellPrice * 1_000);
            assertLe(total, buyPrice * 1_000);
        }
    }
}
