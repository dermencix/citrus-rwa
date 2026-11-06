// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {HalTestBase} from "./HalBuyer.t.sol";
import {CitrusPriceFeed} from "../src/CitrusPriceFeed.sol";
import {HalBuyer} from "../src/HalBuyer.sol";
import {SimClock} from "../src/SimClock.sol";

abstract contract FeedTestBase is HalTestBase {
    bytes32 internal constant FEEDER_ROLE = keccak256("FEEDER_ROLE");
    bytes32 internal constant ORACLE_ADMIN_ROLE = keccak256("ORACLE_ADMIN_ROLE");
    uint32 internal constant HEARTBEAT = 14;
    uint16 internal constant MAX_DEV = 3_000; // 30%

    CitrusPriceFeed internal feed;
    uint256 internal feederKey;
    address internal feeder;
    address internal relayer = makeAddr("relayer");

    function setUp() public virtual override {
        super.setUp();
        (feeder, feederKey) = makeAddrAndKey("feeder");
        vm.startPrank(admin);
        feed = new CitrusPriceFeed(admin, clock, HEARTBEAT, MAX_DEV);
        feed.grantRole(FEEDER_ROLE, feeder);
        hal.setPriceFeed(feed);
        vm.stopPrank();
    }

    function _report(uint32 day, uint256 price) internal pure returns (CitrusPriceFeed.Report memory) {
        return CitrusPriceFeed.Report({
            cropId: WASHINGTON,
            grade: GRADE_A,
            day: day,
            pricePerGram: price,
            sourceHash: keccak256(abi.encode(day))
        });
    }

    function _sign(CitrusPriceFeed.Report memory r, uint256 key) internal view returns (bytes memory) {
        (uint8 v, bytes32 rr, bytes32 s) = vm.sign(key, feed.digest(r));
        return abi.encodePacked(rr, s, v);
    }

    function _submit(uint32 day, uint256 price) internal {
        CitrusPriceFeed.Report memory r = _report(day, price);
        bytes memory sig = _sign(r, feederKey);
        vm.prank(relayer);
        feed.submit(r, sig);
    }

    function _advance(uint32 day) internal {
        vm.prank(admin);
        SimClock(address(clock)).advanceTo(day);
    }
}

contract CitrusPriceFeedTest is FeedTestBase {
    function test_Submit_SignedByFeederRelayedByAnyone() public {
        _advance(7);
        CitrusPriceFeed.Report memory r = _report(7, REF);
        bytes memory sig = _sign(r, feederKey);
        vm.expectEmit(address(feed));
        emit CitrusPriceFeed.PriceReported(WASHINGTON, GRADE_A, 7, REF, r.sourceHash, feeder, false);
        vm.prank(relayer);
        feed.submit(r, sig);
        (uint256 price, uint32 day, bytes32 sourceHash) = feed.latest(WASHINGTON, GRADE_A);
        assertEq(price, REF);
        assertEq(day, 7);
        assertEq(sourceHash, r.sourceHash);
        assertTrue(feed.isFresh(WASHINGTON, GRADE_A));
    }

    function test_FirstReportOnDayZero() public {
        _submit(0, REF);
        (, uint32 day,) = feed.latest(WASHINGTON, GRADE_A);
        assertEq(day, 0);
        assertTrue(feed.isFresh(WASHINGTON, GRADE_A));
    }

    function test_Submit_RevertsForNonFeederSigner() public {
        (address mallory, uint256 malloryKey) = makeAddrAndKey("mallory");
        CitrusPriceFeed.Report memory r = _report(0, REF);
        bytes memory sig = _sign(r, malloryKey);
        vm.expectRevert(abi.encodeWithSelector(CitrusPriceFeed.SignerNotFeeder.selector, mallory));
        feed.submit(r, sig);
    }

    function test_Submit_RevertsWhenSignedFieldsAreChanged() public {
        CitrusPriceFeed.Report memory r = _report(0, REF);
        bytes memory sig = _sign(r, feederKey);
        r.pricePerGram = REF * 2; // tampered after signing -> recovers another address
        vm.expectRevert();
        feed.submit(r, sig);
    }

    function test_Submit_RejectsReplayAndOlderDays() public {
        _advance(10);
        CitrusPriceFeed.Report memory r = _report(5, REF);
        bytes memory sig = _sign(r, feederKey);
        feed.submit(r, sig);
        vm.expectRevert(abi.encodeWithSelector(CitrusPriceFeed.StaleReport.selector, 5, 5));
        feed.submit(r, sig);
        CitrusPriceFeed.Report memory older = _report(4, REF);
        bytes memory olderSig = _sign(older, feederKey);
        vm.expectRevert(abi.encodeWithSelector(CitrusPriceFeed.StaleReport.selector, 4, 5));
        feed.submit(older, olderSig);
    }

    function test_Submit_RejectsFutureDay() public {
        CitrusPriceFeed.Report memory r = _report(1, REF);
        bytes memory sig = _sign(r, feederKey);
        vm.expectRevert(abi.encodeWithSelector(CitrusPriceFeed.FutureReport.selector, 1, 0));
        feed.submit(r, sig);
    }

    function test_Submit_RejectsInvalidFields() public {
        CitrusPriceFeed.Report memory r = _report(0, 0);
        bytes memory sig = _sign(r, feederKey);
        vm.expectRevert(CitrusPriceFeed.InvalidReport.selector);
        feed.submit(r, sig);
        r = _report(0, REF);
        r.grade = 4;
        sig = _sign(r, feederKey);
        vm.expectRevert(CitrusPriceFeed.InvalidReport.selector);
        feed.submit(r, sig);
    }

    function test_Submit_DeviationLimit() public {
        _submit(0, 100e15);
        _advance(2);
        _submit(1, 130e15); // +30%: allowed
        CitrusPriceFeed.Report memory r = _report(2, 170e15); // +30.8%
        bytes memory sig = _sign(r, feederKey);
        vm.expectRevert(
            abi.encodeWithSelector(CitrusPriceFeed.DeviationTooLarge.selector, 130e15, 170e15, MAX_DEV)
        );
        feed.submit(r, sig);
    }

    function testFuzz_Submit_DeviationBoundary(uint256 prev, uint256 next) public {
        prev = bound(prev, 1e12, 1e21);
        next = bound(next, 1, 1e22);
        _submit(0, prev);
        _advance(1);
        CitrusPriceFeed.Report memory r = _report(1, next);
        bytes memory sig = _sign(r, feederKey);
        uint256 diff = next > prev ? next - prev : prev - next;
        bool ok = diff * 10_000 <= prev * MAX_DEV;
        if (!ok) {
            vm.expectRevert(
                abi.encodeWithSelector(CitrusPriceFeed.DeviationTooLarge.selector, prev, next, MAX_DEV)
            );
        }
        feed.submit(r, sig);
        (uint256 stored,,) = feed.latest(WASHINGTON, GRADE_A);
        assertEq(stored, ok ? next : prev);
    }

    function test_AdminSubmit_SkipsDeviationButNotOrder() public {
        _submit(0, 100e15);
        _advance(3);
        CitrusPriceFeed.Report memory r = _report(1, 300e15);
        vm.expectEmit(address(feed));
        emit CitrusPriceFeed.PriceReported(WASHINGTON, GRADE_A, 1, 300e15, r.sourceHash, admin, true);
        vm.prank(admin);
        feed.adminSubmit(r);
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(CitrusPriceFeed.StaleReport.selector, 1, 1));
        feed.adminSubmit(r);
    }

    function test_Freshness_ExpiresAfterHeartbeat() public {
        _submit(0, REF);
        _advance(HEARTBEAT);
        assertTrue(feed.isFresh(WASHINGTON, GRADE_A));
        _advance(HEARTBEAT + 1);
        assertFalse(feed.isFresh(WASHINGTON, GRADE_A));
        assertFalse(feed.isFresh(WASHINGTON, GRADE_B), "no report at all");
    }

    function test_SetConfig() public {
        vm.expectEmit(address(feed));
        emit CitrusPriceFeed.FeedConfigUpdated(7, 500);
        vm.prank(admin);
        feed.setConfig(7, 500);
        assertEq(feed.heartbeatDays(), 7);
        assertEq(feed.maxDeviationBps(), 500);
        vm.startPrank(admin);
        vm.expectRevert(CitrusPriceFeed.InvalidConfig.selector);
        feed.setConfig(0, 500);
        vm.expectRevert(CitrusPriceFeed.InvalidConfig.selector);
        feed.setConfig(7, 10_001);
        vm.stopPrank();
    }

    function test_Unauthorized_AdminSubmitAndSetConfig() public {
        vm.startPrank(relayer);
        vm.expectRevert(
            abi.encodeWithSelector(
                IAccessControl.AccessControlUnauthorizedAccount.selector, relayer, ORACLE_ADMIN_ROLE
            )
        );
        feed.adminSubmit(_report(0, REF));
        vm.expectRevert(
            abi.encodeWithSelector(
                IAccessControl.AccessControlUnauthorizedAccount.selector, relayer, ORACLE_ADMIN_ROLE
            )
        );
        feed.setConfig(7, 500);
        vm.stopPrank();
    }

    // ------------------------------------------------------------------ HalBuyer.syncFromFeed

    function test_Sync_CopiesFreshFeedPrice() public {
        _advance(7);
        _submit(7, REF * 3 / 2);
        (, uint64 limitBefore, uint16 slopeBefore) = _product();
        vm.expectEmit(address(hal));
        emit HalBuyer.ReferenceSynced(WASHINGTON, GRADE_A, 7, REF * 3 / 2, keccak256(abi.encode(uint32(7))));
        vm.prank(relayer);
        hal.syncFromFeed(WASHINGTON, GRADE_A);
        (uint256 ref, uint64 limit, uint16 slope) = _product();
        assertEq(ref, REF * 3 / 2);
        assertEq(limit, limitBefore);
        assertEq(slope, slopeBefore);
        assertEq(_sell(lotA, 10_000), 245 * SIM * 3 / 2, "quotes follow the new reference");
    }

    function test_Sync_RevertsOnStaleOrMissingFeed() public {
        vm.expectRevert(abi.encodeWithSelector(HalBuyer.FeedNotFresh.selector, WASHINGTON, GRADE_A));
        hal.syncFromFeed(WASHINGTON, GRADE_A);
        _submit(0, REF);
        _advance(HEARTBEAT + 1);
        vm.expectRevert(abi.encodeWithSelector(HalBuyer.FeedNotFresh.selector, WASHINGTON, GRADE_A));
        hal.syncFromFeed(WASHINGTON, GRADE_A);
    }

    function test_Sync_RevertsForUnconfiguredProductOrUnsetFeed() public {
        vm.expectRevert(abi.encodeWithSelector(HalBuyer.ProductNotConfigured.selector, WASHINGTON, 3));
        hal.syncFromFeed(WASHINGTON, 3);
        HalBuyer bare = new HalBuyer(admin, sim, harvest, clock);
        vm.expectRevert(HalBuyer.PriceFeedNotSet.selector);
        bare.syncFromFeed(WASHINGTON, GRADE_A);
    }

    function test_Unauthorized_SetPriceFeed() public {
        vm.prank(relayer);
        vm.expectRevert(
            abi.encodeWithSelector(
                IAccessControl.AccessControlUnauthorizedAccount.selector, relayer, bytes32(0)
            )
        );
        hal.setPriceFeed(feed);
    }

    function _product() internal view returns (uint256, uint64, uint16) {
        HalBuyer.Product memory p = hal.product(WASHINGTON, GRADE_A);
        return (p.refPricePerGram, p.dailyLimitGrams, p.slopeBps);
    }
}

/// @dev Random feed reports, syncs and clock moves for the invariant test.
contract FeedHandler is Test {
    CitrusPriceFeed internal feed;
    HalBuyer internal hal;
    SimClock internal clock;
    uint256 internal key;
    address internal admin;
    uint16 internal constant CROP = 1;

    mapping(uint8 grade => uint32) public lastDay;
    mapping(uint8 grade => bool) public reported;
    mapping(uint8 grade => mapping(uint256 price => bool)) public accepted;
    bool public syncMismatch;

    constructor(CitrusPriceFeed feed_, HalBuyer hal_, SimClock clock_, uint256 key_, address admin_) {
        feed = feed_;
        hal = hal_;
        clock = clock_;
        key = key_;
        admin = admin_;
    }

    function report(uint8 gradeSeed, uint32 daySeed, uint256 price) external {
        uint8 grade = uint8(bound(gradeSeed, 1, 2));
        uint32 day = uint32(bound(daySeed, 0, clock.today()));
        price = bound(price, 1e12, 1e18);
        CitrusPriceFeed.Report memory r = CitrusPriceFeed.Report(CROP, grade, day, price, bytes32(price));
        (uint8 v, bytes32 rr, bytes32 s) = vm.sign(key, feed.digest(r));
        try feed.submit(r, abi.encodePacked(rr, s, v)) {
            lastDay[grade] = day;
            reported[grade] = true;
            accepted[grade][price] = true;
        } catch {}
    }

    function sync(uint8 gradeSeed) external {
        uint8 grade = uint8(bound(gradeSeed, 1, 2));
        try hal.syncFromFeed(CROP, grade) {
            (uint256 price,,) = feed.latest(CROP, grade);
            if (hal.product(CROP, grade).refPricePerGram != price) syncMismatch = true;
        } catch {}
    }

    function advance(uint8 daysSeed) external {
        uint32 next = clock.today() + uint32(bound(daysSeed, 1, 10));
        vm.prank(admin);
        clock.advanceTo(next);
    }
}

contract CitrusPriceFeedInvariantTest is FeedTestBase {
    FeedHandler internal handler;

    function setUp() public override {
        super.setUp();
        handler = new FeedHandler(feed, hal, SimClock(address(clock)), feederKey, admin);
        targetContract(address(handler));
    }

    /// Invariant 16: per (crop, grade) the stored day only increases and never passes today.
    function invariant_FeedDayMonotonicAndNotInFuture() public view {
        for (uint8 g = 1; g <= 2; g++) {
            (uint256 price, uint32 day,) = feed.latest(WASHINGTON, g);
            if (!handler.reported(g)) continue;
            assertGt(price, 0);
            assertEq(day, handler.lastDay(g));
            assertLe(day, clock.today());
        }
    }

    /// Invariant 17: a sync sets the Hal reference to the feed's latest price; otherwise the reference
    /// is the admin-configured one or a price the feed accepted.
    function invariant_HalReferenceComesFromFeedOrConfig() public view {
        assertFalse(handler.syncMismatch());
        for (uint8 g = 1; g <= 2; g++) {
            uint256 ref = hal.product(WASHINGTON, g).refPricePerGram;
            uint256 configured = g == GRADE_A ? REF : REF * 8 / 10;
            assertTrue(ref == configured || handler.accepted(g, ref));
        }
    }
}
