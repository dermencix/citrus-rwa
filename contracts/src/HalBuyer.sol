// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ReentrancyGuardTransient} from "@openzeppelin/contracts/utils/ReentrancyGuardTransient.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {Math} from "@openzeppelin/contracts/utils/math/Math.sol";
import {SafeCast} from "@openzeppelin/contracts/utils/math/SafeCast.sol";
import {ISimClock} from "./interfaces/ISimClock.sol";
import {LotSpec} from "./interfaces/ICitrusHarvestToken.sol";
import {CitrusHarvestToken} from "./CitrusHarvestToken.sol";

/// @title HalBuyer
/// @notice NPC wholesale market (design doc §4.10, ADR-0002). Buys active harvest lots for SIM and
///         burns them (consumption). It has a finite budget (its own SIM balance, funded only by
///         reasoned admin mints), a daily limit per crop and grade, and a price that falls as the
///         day's quota fills:
///
///             p(x) = ref * (1 - slope * x / limit),   x = grams already bought today
///
///         A sale of g grams after b grams pays the area under p over [b, b + g], rounded down, so
///         splitting a sale into smaller ones never pays more.
contract HalBuyer is AccessControl, ReentrancyGuardTransient {
    using SafeERC20 for IERC20;

    bytes32 public constant PRICE_SETTER_ROLE = keccak256("PRICE_SETTER_ROLE");
    uint16 public constant BPS_DENOMINATOR = 10_000;

    struct Product {
        uint256 refPricePerGram; // SIM-wei per gram at an empty quota
        uint64 dailyLimitGrams;
        uint16 slopeBps; // how far the price falls when the quota is full (4000 = -40%)
    }

    IERC20 public immutable sim;
    CitrusHarvestToken public immutable harvest;
    ISimClock public immutable clock;

    mapping(uint16 cropId => mapping(uint8 grade => Product)) private _products;
    mapping(uint32 day => mapping(uint16 cropId => mapping(uint8 grade => uint64 grams))) public boughtOn;

    event ProductConfigured(
        uint16 indexed cropId,
        uint8 indexed grade,
        uint256 refPricePerGram,
        uint64 dailyLimitGrams,
        uint16 slopeBps
    );
    event HalPurchase(
        address indexed seller,
        uint256 indexed lotId,
        uint16 cropId,
        uint8 grade,
        uint32 day,
        uint256 grams,
        uint256 totalPrice
    );

    error InvalidProduct();
    error ProductNotConfigured(uint16 cropId, uint8 grade);
    error ZeroAmount();
    error LotNotActive(uint256 lotId);
    error DailyLimitExceeded(uint256 requested, uint256 remaining);
    error PriceBelowMin(uint256 totalPrice, uint256 minTotal);
    error BudgetExceeded(uint256 totalPrice, uint256 budget);

    constructor(address admin, IERC20 sim_, CitrusHarvestToken harvest_, ISimClock clock_) {
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(PRICE_SETTER_ROLE, admin);
        sim = sim_;
        harvest = harvest_;
        clock = clock_;
    }

    // ---------------------------------------------------------------------
    // Price setter
    // ---------------------------------------------------------------------

    function configureProduct(
        uint16 cropId,
        uint8 grade,
        uint256 refPricePerGram,
        uint64 dailyLimitGrams,
        uint16 slopeBps
    ) external onlyRole(PRICE_SETTER_ROLE) {
        if (cropId == 0 || grade == 0 || refPricePerGram == 0 || dailyLimitGrams == 0) revert InvalidProduct();
        if (slopeBps > BPS_DENOMINATOR) revert InvalidProduct();
        _products[cropId][grade] = Product(refPricePerGram, dailyLimitGrams, slopeBps);
        emit ProductConfigured(cropId, grade, refPricePerGram, dailyLimitGrams, slopeBps);
    }

    // ---------------------------------------------------------------------
    // Seller
    // ---------------------------------------------------------------------

    /// @notice Sells `grams` of an active lot to the Hal. The seller must have approved this contract
    ///         as an operator on the harvest token; the tokens are burned, not stored.
    /// @param minPricePerGram Lowest average price the seller accepts (protects against a quota
    ///        filling up between quote and sale).
    function sellToHal(uint256 lotId, uint256 grams, uint256 minPricePerGram)
        external
        nonReentrant
        returns (uint256 totalPrice)
    {
        if (grams == 0) revert ZeroAmount();
        (LotSpec memory spec, Product memory p, uint32 day, uint256 bought) = _context(lotId);
        totalPrice = _priceFor(p, bought, grams);
        uint256 minTotal = minPricePerGram * grams;
        if (totalPrice < minTotal) revert PriceBelowMin(totalPrice, minTotal);
        uint256 available = sim.balanceOf(address(this));
        if (totalPrice > available) revert BudgetExceeded(totalPrice, available);

        // Effects
        boughtOn[day][spec.cropId][spec.grade] = SafeCast.toUint64(bought + grams);
        // The calls above are view reads of our own contracts (lot spec, clock, balance).
        // forge-lint: disable-next-line(reentrancy-events)
        emit HalPurchase(msg.sender, lotId, spec.cropId, spec.grade, day, grams, totalPrice);

        // Interactions: consume the produce, then pay.
        harvest.burn(msg.sender, lotId, grams);
        sim.safeTransfer(msg.sender, totalPrice);
    }

    // ---------------------------------------------------------------------
    // Views
    // ---------------------------------------------------------------------

    /// @notice What `sellToHal(lotId, grams, 0)` would pay right now. Reverts the same way.
    function quote(uint256 lotId, uint256 grams) external view returns (uint256 totalPrice) {
        if (grams == 0) revert ZeroAmount();
        (, Product memory p,, uint256 bought) = _context(lotId);
        totalPrice = _priceFor(p, bought, grams);
    }

    function remainingToday(uint16 cropId, uint8 grade) external view returns (uint256) {
        Product memory p = _products[cropId][grade];
        uint256 bought = boughtOn[clock.today()][cropId][grade];
        return p.dailyLimitGrams > bought ? p.dailyLimitGrams - bought : 0;
    }

    function product(uint16 cropId, uint8 grade) external view returns (Product memory) {
        return _products[cropId][grade];
    }

    function budget() external view returns (uint256) {
        return sim.balanceOf(address(this));
    }

    // ---------------------------------------------------------------------
    // Internal
    // ---------------------------------------------------------------------

    function _context(uint256 lotId)
        private
        view
        returns (LotSpec memory spec, Product memory p, uint32 day, uint256 bought)
    {
        spec = harvest.lotSpec(lotId);
        // Burning is allowed on expired lots (to clear them), so the Hal must refuse them itself.
        if (harvest.isExpired(lotId)) revert LotNotActive(lotId);
        p = _products[spec.cropId][spec.grade];
        if (p.dailyLimitGrams == 0) revert ProductNotConfigured(spec.cropId, spec.grade);
        day = clock.today();
        bought = boughtOn[day][spec.cropId][spec.grade];
    }

    /// @dev Area under p(x) on [bought, bought + grams]:
    ///      ref*g - ref*slope*g*(2b+g) / (2*limit*BPS). The discount rounds up, so the total rounds down.
    function _priceFor(Product memory p, uint256 bought, uint256 grams) private pure returns (uint256) {
        uint256 limit = p.dailyLimitGrams;
        if (bought + grams > limit) revert DailyLimitExceeded(grams, limit - bought);
        uint256 gross = p.refPricePerGram * grams;
        uint256 discount = Math.mulDiv(
            p.refPricePerGram * p.slopeBps,
            grams * (2 * bought + grams),
            2 * limit * BPS_DENOMINATOR,
            Math.Rounding.Ceil
        );
        return gross - discount;
    }
}
