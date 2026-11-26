// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ReentrancyGuardTransient} from "@openzeppelin/contracts/utils/ReentrancyGuardTransient.sol";
import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {IERC1155} from "@openzeppelin/contracts/token/ERC1155/IERC1155.sol";
import {ISimClock} from "./interfaces/ISimClock.sol";
import {ICitrusHarvestToken, LotStatus} from "./interfaces/ICitrusHarvestToken.sol";

/// @title CitrusSpotSettlement
/// @notice On-chain settlement of the v0.4 spot exchange (ADR-0009). Limit orders are signed off-chain
///         with EIP-712 and matched by an off-chain engine; the operator (SETTLER_ROLE) submits matched
///         pairs. The contract checks every signed limit, so the operator cannot trade an order beyond
///         its price or amount; it only decides ordering and liveness.
///
/// Non-custodial: SIM and lot tokens stay in the traders' wallets and are pulled with their approvals
/// at settlement. Each fill is atomic on its own: a failing fill is rolled back alone and reported with
/// `FillFailed`; the other fills of the call settle.
///
/// Rules: one book per lot id; the trade price is the maker's price; the maker pays no fee and the
/// taker pays `feeBps` (taken from the seller's proceeds when the seller is the taker, added to the
/// buyer's payment when the buyer is the taker). Prices are a multiple of `PRICE_TICK`, orders are at
/// least `MIN_ORDER_GRAMS` (a fill may be smaller), an order never trades with the same trader and a
/// post-only order is never the taker.
contract CitrusSpotSettlement is AccessControl, EIP712, ReentrancyGuardTransient {
    using SafeERC20 for IERC20;

    bytes32 public constant SETTLER_ROLE = keccak256("SETTLER_ROLE");
    bytes32 public constant ORDER_TYPEHASH = keccak256(
        "Order(address trader,uint8 side,uint256 lotId,uint256 amount,uint256 pricePerGram,uint32 validUntilDay,uint64 epoch,uint256 salt,bool postOnly)"
    );
    uint8 public constant BUY = 0;
    uint8 public constant SELL = 1;
    uint256 public constant PRICE_TICK = 1e13; // 0.01 SIM/kg in SIM-wei per gram
    uint256 public constant MIN_ORDER_GRAMS = 1_000; // 1 kg
    uint256 public constant MAX_FILLS = 50;
    uint16 public constant BPS_DENOMINATOR = 10_000;
    uint16 public constant MAX_FEE_BPS = 1_000;

    /// @dev `side` is a uint8, not an enum: an out-of-range enum would fail ABI decoding of the whole
    ///      `settle` call, a uint8 only fails its own fill (`InvalidSide`).
    struct Order {
        address trader;
        uint8 side; // 0 = buy, 1 = sell
        uint256 lotId;
        uint256 amount; // grams
        uint256 pricePerGram; // SIM-wei per gram (limit)
        uint32 validUntilDay; // last SimClock day it can trade (inclusive)
        uint64 epoch; // the trader's epoch when signed
        uint256 salt;
        bool postOnly;
    }

    struct Fill {
        Order maker;
        bytes makerSignature;
        Order taker;
        bytes takerSignature;
        uint256 amount; // grams
    }

    ISimClock public immutable clock;
    IERC20 public immutable sim;
    IERC1155 public immutable harvestToken;

    address public treasury;
    uint16 public feeBps;

    mapping(bytes32 orderHash => uint256 grams) public filled;
    mapping(bytes32 orderHash => bool) public cancelled;
    mapping(address trader => uint64) public epoch;

    event Settled(
        bytes32 indexed makerHash,
        bytes32 indexed takerHash,
        uint256 indexed lotId,
        address buyer,
        address seller,
        uint8 makerSide,
        uint256 amount,
        uint256 pricePerGram,
        uint256 fee
    );
    event FillFailed(
        bytes32 indexed makerHash, bytes32 indexed takerHash, uint256 indexed lotId, bytes reason
    );
    event OrderCancelled(bytes32 indexed orderHash, address indexed trader);
    event EpochIncremented(address indexed trader, uint64 epoch);
    event FeeSet(uint16 feeBps);
    event TreasurySet(address treasury);

    // Errors naming the order at fault (the engine marks it stale).
    error InvalidSide(bytes32 orderHash);
    error InvalidPriceTick(bytes32 orderHash, uint256 pricePerGram);
    error OrderTooSmall(bytes32 orderHash, uint256 amount);
    error InvalidSignature(bytes32 orderHash);
    error OrderWasCancelled(bytes32 orderHash);
    error StaleEpoch(bytes32 orderHash, uint64 orderEpoch, uint64 currentEpoch);
    error OrderExpired(bytes32 orderHash, uint32 validUntilDay, uint32 today);
    error Overfill(bytes32 orderHash, uint256 filled, uint256 amount, uint256 orderAmount);
    error PostOnlyTaker(bytes32 orderHash);
    error InsufficientLotBalance(bytes32 orderHash);
    error LotNotApproved(bytes32 orderHash);
    error InsufficientSim(bytes32 orderHash);
    error SimNotApproved(bytes32 orderHash);
    // Errors of the match itself (neither order is at fault).
    error SameSide();
    error LotMismatch();
    error SelfTrade(address trader);
    error PriceNotCrossed(uint256 buyPricePerGram, uint256 sellPricePerGram);
    error InvalidFillAmount();
    error LotNotActive(uint256 lotId, LotStatus status);
    // Other.
    error OnlySelf();
    error EmptyBatch();
    error BatchTooLarge(uint256 length);
    error NotTrader(bytes32 orderHash);
    error ZeroAddress();
    error InvalidFee(uint16 feeBps);

    constructor(
        address admin,
        ISimClock clock_,
        IERC20 sim_,
        IERC1155 harvestToken_,
        address treasury_,
        uint16 feeBps_
    ) EIP712("CitrusSpotSettlement", "1") {
        if (
            admin == address(0) || treasury_ == address(0) || address(clock_) == address(0)
                || address(sim_) == address(0) || address(harvestToken_) == address(0)
        ) revert ZeroAddress();
        if (feeBps_ > MAX_FEE_BPS) revert InvalidFee(feeBps_);
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        clock = clock_;
        sim = sim_;
        harvestToken = harvestToken_;
        treasury = treasury_;
        feeBps = feeBps_;
        // The starting fee is an event too, so an indexer that only reads events knows the rate
        // from the first block (M7 review: the API, the engine and the web read it from there).
        emit FeeSet(feeBps_);
    }

    // ---------------------------------------------------------------------
    // Operator
    // ---------------------------------------------------------------------

    /// @notice Settles matched order pairs in order. A fill that fails is rolled back alone and
    ///         reported with `FillFailed` (the raw revert data as `reason`).
    /// @return settled Per fill, whether it settled.
    function settle(Fill[] calldata fills)
        external
        nonReentrant
        onlyRole(SETTLER_ROLE)
        returns (bool[] memory settled)
    {
        uint256 n = fills.length;
        if (n == 0) revert EmptyBatch();
        if (n > MAX_FILLS) revert BatchTooLarge(n);
        settled = new bool[](n);
        for (uint256 i = 0; i < n; ++i) {
            Fill calldata f = fills[i];
            bytes32 makerHash = hashOrder(f.maker);
            bytes32 takerHash = hashOrder(f.taker);
            // One self-call per fill is the point: it isolates a failing fill.
            // forge-lint: disable-next-line(calls-loop)
            try this.settleOne(f, makerHash, takerHash) {
                settled[i] = true;
            } catch (bytes memory reason) {
                // The only external call before this is our own settleOne, which just reverted.
                // forge-lint: disable-next-line(reentrancy-events)
                emit FillFailed(makerHash, takerHash, f.maker.lotId, reason);
            }
        }
    }

    /// @notice One fill, all or nothing. Only callable by this contract from `settle`, which holds the
    ///         reentrancy lock; the hashes come from `settle`.
    function settleOne(Fill calldata f, bytes32 makerHash, bytes32 takerHash) external {
        if (msg.sender != address(this)) revert OnlySelf();
        uint256 amount = f.amount;
        if (amount == 0) revert InvalidFillAmount();
        Order calldata maker = f.maker;
        Order calldata taker = f.taker;

        // Checks: shape, match, signatures, liveness, remaining amounts, balances and approvals.
        _checkShape(maker, makerHash);
        _checkShape(taker, takerHash);
        if (maker.side == taker.side) revert SameSide();
        if (maker.lotId != taker.lotId) revert LotMismatch();
        if (maker.trader == taker.trader) revert SelfTrade(maker.trader);
        bool takerBuys = taker.side == BUY;
        (Order calldata buy, Order calldata sell) = takerBuys ? (taker, maker) : (maker, taker);
        if (buy.pricePerGram < sell.pricePerGram) {
            revert PriceNotCrossed(buy.pricePerGram, sell.pricePerGram);
        }
        if (taker.postOnly) revert PostOnlyTaker(takerHash);
        _checkSignature(maker, makerHash, f.makerSignature);
        _checkSignature(taker, takerHash, f.takerSignature);
        uint32 today = clock.today();
        _checkLive(maker, makerHash, today);
        _checkLive(taker, takerHash, today);
        uint256 lotId = maker.lotId;
        LotStatus status = ICitrusHarvestToken(address(harvestToken)).lotStatus(lotId);
        if (status != LotStatus.Active) revert LotNotActive(lotId, status);
        _checkRemaining(maker, makerHash, amount);
        _checkRemaining(taker, takerHash, amount);

        uint256 price = maker.pricePerGram;
        (uint256 total, uint256 fee) = quote(price, amount);
        uint256 buyerPays = takerBuys ? total + fee : total;
        uint256 sellerGets = takerBuys ? total : total - fee;
        address buyer = buy.trader;
        address seller = sell.trader;
        bytes32 buyHash = takerBuys ? takerHash : makerHash;
        bytes32 sellHash = takerBuys ? makerHash : takerHash;
        if (harvestToken.balanceOf(seller, lotId) < amount) revert InsufficientLotBalance(sellHash);
        if (!harvestToken.isApprovedForAll(seller, address(this))) revert LotNotApproved(sellHash);
        if (sim.balanceOf(buyer) < buyerPays) revert InsufficientSim(buyHash);
        if (sim.allowance(buyer, address(this)) < buyerPays) revert SimNotApproved(buyHash);

        // Effects
        filled[makerHash] += amount;
        filled[takerHash] += amount;
        // The external calls above are view reads of our own clock and tokens.
        // forge-lint: disable-next-line(reentrancy-events)
        emit Settled(makerHash, takerHash, lotId, buyer, seller, maker.side, amount, price, fee);

        // Interactions
        // `buyer` and `seller` signed the orders checked above; the approvals are theirs.
        // forge-lint: disable-next-line(arbitrary-send-erc20)
        sim.safeTransferFrom(buyer, seller, sellerGets);
        // forge-lint: disable-next-line(arbitrary-send-erc20)
        if (fee > 0) sim.safeTransferFrom(buyer, treasury, fee);
        harvestToken.safeTransferFrom(seller, buyer, lotId, amount, "");
    }

    // ---------------------------------------------------------------------
    // Trader (no operator needed)
    // ---------------------------------------------------------------------

    /// @notice Cancels one signed order for good.
    function cancel(Order calldata order) external {
        bytes32 orderHash = hashOrder(order);
        if (msg.sender != order.trader) revert NotTrader(orderHash);
        if (cancelled[orderHash]) revert OrderWasCancelled(orderHash);
        cancelled[orderHash] = true;
        // No external call here: hashOrder is a view of this contract.
        // forge-lint: disable-next-line(reentrancy-events)
        emit OrderCancelled(orderHash, msg.sender);
    }

    /// @notice Invalidates every order the caller has signed with an older epoch.
    function incrementEpoch() external {
        uint64 e = ++epoch[msg.sender];
        emit EpochIncremented(msg.sender, e);
    }

    // ---------------------------------------------------------------------
    // Admin
    // ---------------------------------------------------------------------

    function setFeeBps(uint16 feeBps_) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (feeBps_ > MAX_FEE_BPS) revert InvalidFee(feeBps_);
        feeBps = feeBps_;
        emit FeeSet(feeBps_);
    }

    function setTreasury(address treasury_) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (treasury_ == address(0)) revert ZeroAddress();
        treasury = treasury_;
        emit TreasurySet(treasury_);
    }

    // ---------------------------------------------------------------------
    // Views
    // ---------------------------------------------------------------------

    /// @notice EIP-712 digest of an order (`eth_signTypedData_v4` signs the same); also its id.
    function hashOrder(Order calldata o) public view returns (bytes32) {
        return _hashTypedDataV4(
            keccak256(
                abi.encode(
                    ORDER_TYPEHASH,
                    o.trader,
                    o.side,
                    o.lotId,
                    o.amount,
                    o.pricePerGram,
                    o.validUntilDay,
                    o.epoch,
                    o.salt,
                    o.postOnly
                )
            )
        );
    }

    /// @notice Trade value and taker fee. The fee is rounded down; with prices on `PRICE_TICK` the
    ///         total is a multiple of 10^13 and the division is exact.
    function quote(uint256 pricePerGram, uint256 amount) public view returns (uint256 total, uint256 fee) {
        total = pricePerGram * amount;
        fee = total * feeBps / BPS_DENOMINATOR;
    }

    // ---------------------------------------------------------------------
    // Internal
    // ---------------------------------------------------------------------

    function _checkShape(Order calldata o, bytes32 h) private pure {
        if (o.side > SELL) revert InvalidSide(h);
        if (o.pricePerGram == 0 || o.pricePerGram % PRICE_TICK != 0) {
            revert InvalidPriceTick(h, o.pricePerGram);
        }
        if (o.amount < MIN_ORDER_GRAMS) revert OrderTooSmall(h, o.amount);
    }

    function _checkSignature(Order calldata o, bytes32 h, bytes calldata signature) private pure {
        (address signer, ECDSA.RecoverError err,) = ECDSA.tryRecover(h, signature);
        if (err != ECDSA.RecoverError.NoError || signer != o.trader) revert InvalidSignature(h);
    }

    function _checkLive(Order calldata o, bytes32 h, uint32 today) private view {
        if (cancelled[h]) revert OrderWasCancelled(h);
        uint64 current = epoch[o.trader];
        if (o.epoch != current) revert StaleEpoch(h, o.epoch, current);
        if (today > o.validUntilDay) revert OrderExpired(h, o.validUntilDay, today);
    }

    function _checkRemaining(Order calldata o, bytes32 h, uint256 amount) private view {
        uint256 done = filled[h];
        if (amount > o.amount - done) revert Overfill(h, done, amount, o.amount);
    }
}
