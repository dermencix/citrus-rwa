// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {SpotTestBase} from "../utils/SpotTestBase.sol";
import {CitrusSpotSettlement} from "../../src/CitrusSpotSettlement.sol";
import {MockSIM} from "../../src/MockSIM.sol";
import {SimClock} from "../../src/SimClock.sol";
import {CitrusHarvestToken} from "../../src/CitrusHarvestToken.sol";

/// @notice Random traders sign orders (some malformed, badly signed, post-only, short-lived or with a
///         future epoch), the operator settles random pairs and replays, traders cancel, bump their
///         epoch and toggle approvals, and the clock moves past order and lot expiry. Ghost state is
///         kept from the handler's own actions, never read back from the contract.
contract SpotHandler is Test {
    uint256 internal constant TICK = 1e13;
    uint256 internal constant MIN = 1_000;
    uint256 internal constant MAX_ORDERS = 48;

    struct Stored {
        CitrusSpotSettlement.Order o;
        bytes sig;
        bool badSig;
    }

    CitrusSpotSettlement internal spot;
    MockSIM internal sim;
    CitrusHarvestToken internal harvest;
    SimClock internal clock;
    address internal admin;
    address internal settler;
    address internal treasury;
    uint256 internal lotId;
    uint32 internal lotExpiry;
    address[] internal traders;
    mapping(address trader => uint256 key) internal keys;

    Stored[] internal stored;
    mapping(bytes32 orderHash => uint256 grams) public ghostFilled;
    mapping(bytes32 orderHash => bool) public ghostCancelled;
    mapping(address trader => uint64) internal ghostEpoch;

    uint256 public settledFills;
    uint256 public illegalFills; // a settled fill that breaks #19, #20, #22, #29 or #30
    uint256 public overfills; // #18 / #23
    uint256 public paymentMismatches; // #21

    constructor(
        CitrusSpotSettlement spot_,
        MockSIM sim_,
        CitrusHarvestToken harvest_,
        SimClock clock_,
        address admin_,
        address settler_,
        address treasury_,
        uint256 lotId_,
        uint32 lotExpiry_,
        address[] memory traders_,
        uint256[] memory keys_
    ) {
        spot = spot_;
        sim = sim_;
        harvest = harvest_;
        clock = clock_;
        admin = admin_;
        settler = settler_;
        treasury = treasury_;
        lotId = lotId_;
        lotExpiry = lotExpiry_;
        traders = traders_;
        for (uint256 i = 0; i < traders_.length; ++i) {
            keys[traders_[i]] = keys_[i];
        }
    }

    // ---------------------------------------------------------------------
    // Actions
    // ---------------------------------------------------------------------

    function newOrder(
        uint256 traderSeed,
        bool buy,
        uint256 amountSeed,
        uint256 priceSeed,
        uint256 validSeed,
        uint256 flags
    ) external {
        if (stored.length >= MAX_ORDERS) return;
        address t = traders[traderSeed % traders.length];
        uint256 price = bound(priceSeed, 2_000, 3_000) * TICK;
        if (flags % 11 == 0) price += 1; // off tick
        uint64 e = ghostEpoch[t];
        if (flags % 13 == 0) e += 1; // not yet valid
        CitrusSpotSettlement.Order memory o = CitrusSpotSettlement.Order({
            trader: t,
            side: flags % 17 == 0 ? 2 : (buy ? 0 : 1),
            lotId: lotId,
            amount: bound(amountSeed, 500, 20_000),
            pricePerGram: price,
            validUntilDay: clock.today() + uint32(bound(validSeed, 0, 20)),
            epoch: e,
            salt: stored.length,
            postOnly: flags % 5 == 0
        });
        bool badSig = flags % 7 == 0;
        address signer = badSig ? traders[(traderSeed % traders.length + 1) % traders.length] : t;
        _store(o, signer, badSig);
    }

    /// @dev A fresh crossing pair, so that fills actually happen; both orders stay for replays. Its only
    ///      possible flaw is a post-only taker (one pair in four), which must not settle.
    function newCrossingPair(uint256 buyerSeed, uint256 priceSeed, uint256 amountSeed, uint256 fillSeed)
        external
    {
        if (stored.length + 2 > MAX_ORDERS) return;
        address b = traders[buyerSeed % traders.length];
        address s = traders[(buyerSeed % traders.length + 1) % traders.length];
        uint256 price = bound(priceSeed, 2_000, 3_000) * TICK;
        uint256 amount = bound(amountSeed, MIN, 20_000);
        uint32 until = clock.today() + 30;
        bool buyerMakes = fillSeed % 2 == 0;
        bool postOnlyTaker = priceSeed % 4 == 0;
        CitrusSpotSettlement.Order memory bid = _valid(b, 0, amount, price + TICK, until);
        CitrusSpotSettlement.Order memory ask = _valid(s, 1, amount, price, until);
        ask.salt = bid.salt + 1;
        if (buyerMakes) ask.postOnly = postOnlyTaker;
        else bid.postOnly = postOnlyTaker;
        uint256 i = _store(bid, b, false);
        uint256 j = _store(ask, s, false);
        _settle(buyerMakes ? i : j, buyerMakes ? j : i, bound(fillSeed, 1, amount));
    }

    function settlePair(uint256 i, uint256 j, uint256 amountSeed) external {
        if (stored.length < 2) return;
        _settle(i % stored.length, j % stored.length, bound(amountSeed, 0, 20_000));
    }

    function cancel(uint256 i) external {
        if (stored.length == 0) return;
        CitrusSpotSettlement.Order memory o = stored[i % stored.length].o;
        bytes32 h = spot.hashOrder(o);
        vm.prank(o.trader);
        try spot.cancel(o) {
            ghostCancelled[h] = true;
        } catch {}
    }

    function incrementEpoch(uint256 traderSeed) external {
        address t = traders[traderSeed % traders.length];
        vm.prank(t);
        spot.incrementEpoch();
        ghostEpoch[t]++;
    }

    function toggleApproval(uint256 traderSeed, bool lots) external {
        address t = traders[traderSeed % traders.length];
        vm.startPrank(t);
        if (lots) {
            harvest.setApprovalForAll(address(spot), !harvest.isApprovedForAll(t, address(spot)));
        } else {
            sim.approve(address(spot), sim.allowance(t, address(spot)) == 0 ? type(uint256).max : 0);
        }
        vm.stopPrank();
    }

    function advanceClock(uint256 daysSeed) external {
        uint32 today = clock.today();
        if (today > lotExpiry + 5) return;
        vm.prank(admin);
        clock.advanceTo(today + uint32(bound(daysSeed, 1, 5)));
    }

    // ---------------------------------------------------------------------
    // Internal
    // ---------------------------------------------------------------------

    function _valid(address t, uint8 side, uint256 amount, uint256 price, uint32 until)
        internal
        view
        returns (CitrusSpotSettlement.Order memory)
    {
        return CitrusSpotSettlement.Order({
            trader: t,
            side: side,
            lotId: lotId,
            amount: amount,
            pricePerGram: price,
            validUntilDay: until,
            epoch: ghostEpoch[t],
            salt: stored.length,
            postOnly: false
        });
    }

    function _store(CitrusSpotSettlement.Order memory o, address signer, bool badSig)
        internal
        returns (uint256)
    {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(keys[signer], spot.hashOrder(o));
        stored.push(Stored({o: o, sig: abi.encodePacked(r, s, v), badSig: badSig}));
        return stored.length - 1;
    }

    function _settle(uint256 i, uint256 j, uint256 amount) internal {
        Stored memory m = stored[i];
        Stored memory t = stored[j];
        bytes32 mh = spot.hashOrder(m.o);
        bytes32 th = spot.hashOrder(t.o);
        bool takerBuys = t.o.side == 0;
        address buyer = takerBuys ? t.o.trader : m.o.trader;
        address seller = takerBuys ? m.o.trader : t.o.trader;
        int256 buyerBefore = int256(sim.balanceOf(buyer));
        int256 sellerBefore = int256(sim.balanceOf(seller));
        int256 treasuryBefore = int256(sim.balanceOf(treasury));

        CitrusSpotSettlement.Fill[] memory fills = new CitrusSpotSettlement.Fill[](1);
        fills[0] = CitrusSpotSettlement.Fill({
            maker: m.o, makerSignature: m.sig, taker: t.o, takerSignature: t.sig, amount: amount
        });
        vm.prank(settler);
        if (!spot.settle(fills)[0]) return;
        settledFills++;

        if (!_legit(m, mh, amount, false) || !_legit(t, th, amount, true)) illegalFills++;
        if (m.o.side == t.o.side || m.o.lotId != t.o.lotId || m.o.trader == t.o.trader) illegalFills++;
        uint256 buyLimit = takerBuys ? t.o.pricePerGram : m.o.pricePerGram;
        uint256 sellLimit = takerBuys ? m.o.pricePerGram : t.o.pricePerGram;
        if (buyLimit < sellLimit) illegalFills++;
        if (ghostFilled[mh] + amount > m.o.amount || ghostFilled[th] + amount > t.o.amount) overfills++;
        ghostFilled[mh] += amount;
        ghostFilled[th] += amount;

        int256 paid = buyerBefore - int256(sim.balanceOf(buyer));
        int256 received = int256(sim.balanceOf(seller)) - sellerBefore;
        int256 fee = int256(sim.balanceOf(treasury)) - treasuryBefore;
        uint256 total = m.o.pricePerGram * amount; // trade at the maker's price
        if (paid != received + fee || uint256(paid) != (takerBuys ? total + uint256(fee) : total)) {
            paymentMismatches++;
        }
    }

    function _legit(Stored memory s, bytes32 h, uint256 amount, bool isTaker) internal view returns (bool) {
        CitrusSpotSettlement.Order memory o = s.o;
        uint32 today = clock.today();
        return !s.badSig && !ghostCancelled[h] && o.epoch == ghostEpoch[o.trader] && today <= o.validUntilDay
            && today <= lotExpiry && o.side <= 1 && o.pricePerGram % TICK == 0 && o.amount >= MIN
            && amount > 0 && !(isTaker && o.postOnly);
    }

    // ---------------------------------------------------------------------
    // Views for the invariants
    // ---------------------------------------------------------------------

    function storedCount() external view returns (uint256) {
        return stored.length;
    }

    function storedOrder(uint256 i) external view returns (CitrusSpotSettlement.Order memory) {
        return stored[i].o;
    }
}

contract SpotInvariantTest is SpotTestBase {
    SpotHandler internal handler;
    address internal third;
    address[] internal traders;
    uint256 internal simTotal;
    uint256 internal lotTotal;

    function setUp() public override {
        super.setUp();
        uint256 thirdKey;
        (third, thirdKey) = makeAddrAndKey("third");
        vm.startPrank(admin);
        sim.mint(seller, BIDDER_SIM, "test");
        sim.mint(third, BIDDER_SIM, "test");
        vm.stopPrank();
        vm.startPrank(lotMinter);
        harvest.mint(bidder, lotId, SELLER_GRAMS);
        harvest.mint(third, lotId, SELLER_GRAMS);
        vm.stopPrank();
        _approveAll(third);

        traders = [seller, bidder, third];
        uint256[] memory keys = new uint256[](3);
        keys[0] = sellerKey;
        keys[1] = bidderKey;
        keys[2] = thirdKey;
        handler = new SpotHandler(
            spot, sim, harvest, clock, admin, settler, treasury, lotId, LOT_EXPIRY, traders, keys
        );
        for (uint256 i = 0; i < traders.length; ++i) {
            simTotal += sim.balanceOf(traders[i]);
            lotTotal += harvest.balanceOf(traders[i], lotId);
        }
        simTotal += sim.balanceOf(treasury);
        targetContract(address(handler));
    }

    /// @dev #18, #23: an order never fills beyond its amount, and the chain's count is exactly what was
    ///      settled through it, however often it was resubmitted.
    function invariant_FilledWithinAmountAndMatchesSettlements() public view {
        assertEq(handler.overfills(), 0);
        uint256 n = handler.storedCount();
        for (uint256 i = 0; i < n; ++i) {
            CitrusSpotSettlement.Order memory o = handler.storedOrder(i);
            bytes32 h = spot.hashOrder(o);
            assertLe(spot.filled(h), o.amount);
            assertEq(spot.filled(h), handler.ghostFilled(h));
            assertEq(spot.cancelled(h), handler.ghostCancelled(h));
        }
    }

    /// @dev #19, #20, #22, #29, #30: no cancelled, stale-epoch, expired, expired-lot, badly signed,
    ///      malformed, self-matched, uncrossed or post-only-taker order ever settles.
    function invariant_NoIllegalFill() public view {
        assertEq(handler.illegalFills(), 0);
    }

    /// @dev #21: per fill buyer pays = seller receives + fee; overall SIM and lot grams are conserved and
    ///      the contract never holds either.
    function invariant_ValueConserved() public view {
        assertEq(handler.paymentMismatches(), 0);
        uint256 simNow = sim.balanceOf(treasury);
        uint256 lotNow;
        for (uint256 i = 0; i < traders.length; ++i) {
            simNow += sim.balanceOf(traders[i]);
            lotNow += harvest.balanceOf(traders[i], lotId);
        }
        assertEq(simNow, simTotal);
        assertEq(lotNow, lotTotal);
        assertEq(sim.balanceOf(address(spot)), 0);
        assertEq(harvest.balanceOf(address(spot), lotId), 0);
    }

    /// @dev The handler does settle fills (a crossing pair, then a replay of it that overfills).
    function test_HandlerSettlesAndRejectsReplay() public {
        handler.newCrossingPair(0, 2_501, 5_000, 4_000); // price seed not a multiple of 4: no post-only taker
        assertEq(handler.settledFills(), 1);
        handler.settlePair(0, 1, 5_000);
        handler.settlePair(1, 0, 1_000);
        assertEq(handler.settledFills(), 2);
        assertEq(handler.overfills() + handler.illegalFills() + handler.paymentMismatches(), 0);
    }
}
