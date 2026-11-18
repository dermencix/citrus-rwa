// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IERC1155Errors} from "@openzeppelin/contracts/interfaces/draft-IERC6093.sol";
import {CitrusTestBase} from "./utils/CitrusTestBase.sol";
import {HalBuyer} from "../src/HalBuyer.sol";
import {SimClock} from "../src/SimClock.sol";
import {MockSIM} from "../src/MockSIM.sol";
import {CitrusHarvestToken} from "../src/CitrusHarvestToken.sol";
import {LotSpec} from "../src/interfaces/ICitrusHarvestToken.sol";

abstract contract HalTestBase is CitrusTestBase {
    bytes32 internal constant PRICE_SETTER_ROLE = keccak256("PRICE_SETTER_ROLE");
    uint256 internal constant REF = 25e15; // 25 SIM/kg
    uint64 internal constant LIMIT = 100_000; // 100 kg per day
    uint16 internal constant SLOPE = 4_000; // price falls 40% across the quota
    uint256 internal constant BUDGET = 100_000 * SIM;
    uint8 internal constant GRADE_B = 2;

    address internal lotMinter = makeAddr("lotMinter");
    HalBuyer internal hal;
    uint256 internal lotA; // Washington, grade A, expires day 134
    uint256 internal lotB; // Washington, grade B

    function setUp() public virtual override {
        super.setUp();
        vm.startPrank(admin);
        hal = new HalBuyer(admin, sim, harvest, clock);
        harvest.grantRole(LOT_MANAGER_ROLE, lotMinter);
        harvest.grantRole(MINTER_ROLE, lotMinter);
        sim.mint(address(hal), BUDGET, "hal budget");
        hal.configureProduct(WASHINGTON, GRADE_A, REF, LIMIT, SLOPE);
        hal.configureProduct(WASHINGTON, GRADE_B, REF * 8 / 10, LIMIT, SLOPE);
        vm.stopPrank();

        lotA = _lot(GRADE_A);
        lotB = _lot(GRADE_B);
        vm.startPrank(lotMinter);
        harvest.mint(ayse, lotA, 500_000);
        harvest.mint(ayse, lotB, 500_000);
        vm.stopPrank();
        vm.prank(ayse);
        harvest.setApprovalForAll(address(hal), true);
    }

    function _lot(uint8 grade) internal returns (uint256) {
        vm.prank(lotMinter);
        return harvest.getOrCreateLot(
            LotSpec({
                cropId: WASHINGTON,
                grade: grade,
                locationId: LOCATION_KUMLUCA,
                harvestWeek: 14,
                storageClass: COLD_STORAGE,
                expiryDay: 134
            })
        );
    }

    function _sell(uint256 lotId, uint256 grams) internal returns (uint256) {
        vm.prank(ayse);
        return hal.sellToHal(lotId, grams, 0);
    }
}

contract HalBuyerTest is HalTestBase {
    function test_Sell_PaysAreaUnderCurveAndBurns() public {
        uint256 simBefore = sim.balanceOf(ayse);
        uint256 supplyBefore = harvest.totalSupply(lotA);

        // 10 kg from an empty quota: 250 SIM gross minus 0.4 * 250 * (10/100) / 2 = 5 SIM.
        uint256 paid = _sell(lotA, 10_000);

        assertEq(paid, 245 * SIM);
        assertEq(sim.balanceOf(ayse) - simBefore, 245 * SIM);
        assertEq(sim.balanceOf(address(hal)), BUDGET - 245 * SIM);
        assertEq(supplyBefore - harvest.totalSupply(lotA), 10_000, "Hal burns what it buys");
        assertEq(harvest.balanceOf(address(hal), lotA), 0, "Hal keeps no stock");
        assertEq(hal.boughtOn(0, WASHINGTON, GRADE_A), 10_000);
    }

    function test_FullQuotaAveragesToEightyPercentOfRef() public {
        // Linear price from 100% to 60%: the average over the whole quota is 80%.
        assertEq(_sell(lotA, LIMIT), 2_000 * SIM);
        assertEq(hal.remainingToday(WASHINGTON, GRADE_A), 0);
    }

    function test_QuotesMatchSalesAndPriceFallsAsQuotaFills() public {
        uint256 first = hal.quote(lotA, 10_000);
        assertEq(_sell(lotA, 10_000), first);
        uint256 second = hal.quote(lotA, 10_000);
        assertLt(second, first, "later grams are cheaper");
        assertEq(_sell(lotA, 10_000), second);
    }

    function test_GradesHaveSeparateQuotasAndPrices() public {
        _sell(lotA, LIMIT);
        assertEq(_sell(lotB, LIMIT), 1_600 * SIM); // grade B ref is 80% of A
    }

    function test_DailyLimit_RevertsThenResetsNextDay() public {
        _sell(lotA, 90_000);
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(HalBuyer.DailyLimitExceeded.selector, 20_000, 10_000));
        hal.sellToHal(lotA, 20_000, 0);

        _advanceTo(1);
        assertEq(hal.remainingToday(WASHINGTON, GRADE_A), LIMIT);
        _sell(lotA, 20_000);
    }

    function test_MinPrice_ProtectsSeller() public {
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(HalBuyer.PriceBelowMin.selector, 245 * SIM, 250 * SIM));
        hal.sellToHal(lotA, 10_000, REF);
    }

    function test_ExpiredLot_IsRefused() public {
        _advanceTo(135);
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(HalBuyer.LotNotActive.selector, lotA));
        hal.sellToHal(lotA, 1_000, 0);
    }

    function test_UnconfiguredProduct_IsRefused() public {
        uint256 lotC = _lot(3);
        vm.prank(lotMinter);
        harvest.mint(ayse, lotC, 1_000);
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(HalBuyer.ProductNotConfigured.selector, WASHINGTON, 3));
        hal.sellToHal(lotC, 1_000, 0);
    }

    function test_Budget_CanRunOut() public {
        vm.prank(admin);
        hal.configureProduct(WASHINGTON, GRADE_A, 10 ether, LIMIT, SLOPE); // absurdly high price
        vm.prank(ayse);
        vm.expectRevert(); // BudgetExceeded
        hal.sellToHal(lotA, 50_000, 0);
        assertEq(sim.balanceOf(address(hal)), BUDGET, "nothing paid");
    }

    function test_RequiresSellerApproval() public {
        vm.prank(ayse);
        harvest.setApprovalForAll(address(hal), false);
        vm.prank(ayse);
        vm.expectRevert(
            abi.encodeWithSelector(IERC1155Errors.ERC1155MissingApprovalForAll.selector, address(hal), ayse)
        );
        hal.sellToHal(lotA, 1_000, 0);
    }

    function test_ConfigureProduct_RoleAndValidation() public {
        vm.prank(ayse);
        _expectUnauthorized(ayse, PRICE_SETTER_ROLE);
        hal.configureProduct(WASHINGTON, GRADE_A, REF, LIMIT, SLOPE);

        vm.startPrank(admin);
        vm.expectRevert(HalBuyer.InvalidProduct.selector);
        hal.configureProduct(WASHINGTON, GRADE_A, REF, LIMIT, 10_001);
        vm.expectRevert(HalBuyer.InvalidProduct.selector);
        hal.configureProduct(WASHINGTON, GRADE_A, 0, LIMIT, SLOPE);
        vm.stopPrank();
    }

    /// The quota cannot drop below what was bought today; tomorrow it can.
    function test_ConfigureProduct_CannotDropBelowBoughtToday() public {
        _sell(lotA, 90_000);
        vm.startPrank(admin);
        vm.expectRevert(abi.encodeWithSelector(HalBuyer.LimitBelowBoughtToday.selector, 50_000, 90_000));
        hal.configureProduct(WASHINGTON, GRADE_A, REF, 50_000, SLOPE);
        hal.configureProduct(WASHINGTON, GRADE_A, REF, 90_000, SLOPE); // exactly what was bought
        vm.stopPrank();
        assertEq(hal.remainingToday(WASHINGTON, GRADE_A), 0);
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(HalBuyer.DailyLimitExceeded.selector, 1_000, 0));
        hal.sellToHal(lotA, 1_000, 0);

        // Other grades and the next day are not held back by today's grade A purchases.
        vm.startPrank(admin);
        hal.configureProduct(WASHINGTON, GRADE_B, REF, 50_000, SLOPE);
        clock.advanceTo(clock.today() + 1);
        hal.configureProduct(WASHINGTON, GRADE_A, REF, 50_000, SLOPE);
        vm.stopPrank();
        assertEq(hal.remainingToday(WASHINGTON, GRADE_A), 50_000);
    }

    /// Splitting a sale never pays more than selling at once, and costs at most 1 wei of rounding.
    function testFuzz_SplittingDoesNotPay(uint256 already, uint256 g1, uint256 g2) public {
        already = bound(already, 0, LIMIT - 2);
        g1 = bound(g1, 1, LIMIT - already - 1);
        g2 = bound(g2, 1, LIMIT - already - g1);
        if (already > 0) _sell(lotA, already);

        uint256 single = hal.quote(lotA, g1 + g2);
        uint256 split = _sell(lotA, g1);
        split += _sell(lotA, g2);
        assertLe(split, single);
        assertGe(split + 1, single);
    }

    function testFuzz_PaymentIsBetweenFloorAndRefPrice(uint256 grams) public {
        grams = bound(grams, 1, LIMIT);
        uint256 paid = _sell(lotA, grams);
        assertLe(paid, REF * grams);
        assertGe(paid, REF * grams * (BPS - SLOPE) / BPS); // never below the fully-filled price
    }

    uint256 internal constant BPS = 10_000;
}

/// @dev Random sales and clock moves against the Hal.
contract HalHandler is Test {
    HalBuyer internal hal;
    SimClock internal clock;
    CitrusHarvestToken internal harvest;
    uint256[] internal lots;
    address internal seller;

    uint256 public ghostPaid;
    uint256 public ghostBurned;
    bool public limitBroken;
    bool public lowerLimitAccepted;

    constructor(
        HalBuyer hal_,
        SimClock clock_,
        CitrusHarvestToken harvest_,
        uint256[] memory lots_,
        address seller_
    ) {
        hal = hal_;
        clock = clock_;
        harvest = harvest_;
        lots = lots_;
        seller = seller_;
    }

    function sell(uint256 lotSeed, uint256 grams) external {
        uint256 lotId = lots[lotSeed % lots.length];
        grams = bound(grams, 1, 60_000);
        vm.prank(seller);
        uint256 paid = hal.sellToHal(lotId, grams, 0);
        ghostPaid += paid;
        ghostBurned += grams;
        uint8 grade = harvest.lotSpec(lotId).grade;
        if (hal.boughtOn(clock.today(), 1, grade) > hal.product(1, grade).dailyLimitGrams) {
            limitBroken = true;
        }
    }

    /// The price setter changes a quota mid-day, sometimes below what was already bought.
    function reconfigure(uint256 gradeSeed, uint256 limit) external {
        uint8 grade = uint8(1 + gradeSeed % 2);
        limit = bound(limit, 1, 120_000);
        HalBuyer.Product memory p = hal.product(1, grade);
        uint256 bought = hal.boughtOn(clock.today(), 1, grade);
        try hal.configureProduct(1, grade, p.refPricePerGram, uint64(limit), p.slopeBps) {
            if (limit < bought) lowerLimitAccepted = true;
        } catch {}
    }

    function advance(uint256 days_) external {
        clock.advanceTo(clock.today() + uint32(bound(days_, 1, 3)));
    }
}

contract HalBuyerInvariantTest is HalTestBase {
    HalHandler internal handler;
    uint256 internal initialSupply;

    function setUp() public override {
        super.setUp();
        uint256[] memory lots = new uint256[](2);
        (lots[0], lots[1]) = (lotA, lotB);
        handler = new HalHandler(hal, clock, harvest, lots, ayse);
        vm.startPrank(admin);
        clock.grantRole(CLOCK_KEEPER_ROLE, address(handler));
        hal.grantRole(PRICE_SETTER_ROLE, address(handler));
        vm.stopPrank();
        initialSupply = harvest.totalSupply(lotA) + harvest.totalSupply(lotB);
        targetContract(address(handler));
    }

    /// Invariant 15: the Hal only spends its budget and never exceeds a daily limit, also when the
    /// limit is reconfigured during the day (it cannot drop below today's purchases).
    function invariant_HalSpendsOnlyItsBudget() public view {
        assertEq(sim.balanceOf(address(hal)) + handler.ghostPaid(), BUDGET);
        assertFalse(handler.limitBroken());
        assertFalse(handler.lowerLimitAccepted());
        for (uint8 grade = 1; grade <= 2; grade++) {
            assertLe(
                hal.boughtOn(clock.today(), WASHINGTON, grade), hal.product(WASHINGTON, grade).dailyLimitGrams
            );
            hal.remainingToday(WASHINGTON, grade); // never reverts
        }
    }

    function invariant_EverythingBoughtIsBurned() public view {
        assertEq(harvest.totalSupply(lotA) + harvest.totalSupply(lotB) + handler.ghostBurned(), initialSupply);
        assertEq(harvest.balanceOf(address(hal), lotA) + harvest.balanceOf(address(hal), lotB), 0);
    }
}
