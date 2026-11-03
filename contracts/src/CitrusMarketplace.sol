// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ReentrancyGuardTransient} from "@openzeppelin/contracts/utils/ReentrancyGuardTransient.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {IERC721} from "@openzeppelin/contracts/token/ERC721/IERC721.sol";
import {IERC1155} from "@openzeppelin/contracts/token/ERC1155/IERC1155.sol";

/// @title CitrusMarketplace
/// @notice Non-custodial fixed-price listings for tree NFTs and harvest lot tokens, paid in SIM.
///         Assets stay in the seller's wallet until a purchase settles payment and asset atomically.
contract CitrusMarketplace is AccessControl, ReentrancyGuardTransient {
    using SafeERC20 for IERC20;

    uint16 public constant BPS_DENOMINATOR = 10_000;
    uint16 public constant MAX_FEE_BPS = 1_000;

    enum AssetType {
        Tree,
        Harvest
    }

    struct Listing {
        address seller;
        AssetType assetType;
        uint256 tokenId;
        uint256 remaining; // 1 for a tree, grams for a harvest lot
        uint256 pricePerUnit; // SIM-wei per tree / per gram
        bool active;
    }

    IERC20 public immutable sim;
    IERC721 public immutable trees;
    IERC1155 public immutable harvestToken;

    address public treasury;
    uint16 public feeBps;
    uint256 public listingCount;
    mapping(uint256 listingId => Listing) private _listings;

    event Listed(
        uint256 indexed listingId,
        address indexed seller,
        AssetType assetType,
        uint256 indexed tokenId,
        uint256 amount,
        uint256 pricePerUnit
    );
    event PriceUpdated(uint256 indexed listingId, uint256 pricePerUnit);
    event Cancelled(uint256 indexed listingId);
    event Purchased(
        uint256 indexed listingId,
        address indexed buyer,
        address indexed seller,
        uint256 amount,
        uint256 totalPrice,
        uint256 fee
    );
    event FeeSet(uint16 feeBps);
    event TreasurySet(address treasury);

    error InvalidAmount();
    error InvalidPrice();
    error InvalidFee(uint16 feeBps);
    error ZeroAddress();
    error NotAssetOwner();
    error MarketplaceNotApproved();
    error UnknownListing(uint256 listingId);
    error ListingInactive(uint256 listingId);
    error NotSeller(uint256 listingId);
    error SelfPurchase();
    error PriceAboveMax(uint256 pricePerUnit, uint256 maxPricePerUnit);
    error ListingStale(uint256 listingId);

    constructor(
        address admin,
        IERC20 sim_,
        IERC721 trees_,
        IERC1155 harvestToken_,
        address treasury_,
        uint16 feeBps_
    ) {
        if (treasury_ == address(0)) revert ZeroAddress();
        if (feeBps_ > MAX_FEE_BPS) revert InvalidFee(feeBps_);
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        sim = sim_;
        trees = trees_;
        harvestToken = harvestToken_;
        treasury = treasury_;
        feeBps = feeBps_;
    }

    // ---------------------------------------------------------------------
    // Seller
    // ---------------------------------------------------------------------

    function list(AssetType assetType, uint256 tokenId, uint256 amount, uint256 pricePerUnit)
        external
        returns (uint256 listingId)
    {
        if (pricePerUnit == 0) revert InvalidPrice();
        if (assetType == AssetType.Tree) {
            if (amount != 1) revert InvalidAmount();
        } else if (amount == 0) {
            revert InvalidAmount();
        }
        if (!_sellerHolds(msg.sender, assetType, tokenId, amount)) revert NotAssetOwner();
        if (!_isApproved(msg.sender, assetType, tokenId)) revert MarketplaceNotApproved();

        listingId = ++listingCount;
        _listings[listingId] = Listing({
            seller: msg.sender,
            assetType: assetType,
            tokenId: tokenId,
            remaining: amount,
            pricePerUnit: pricePerUnit,
            active: true
        });
        emit Listed(listingId, msg.sender, assetType, tokenId, amount, pricePerUnit);
    }

    function updatePrice(uint256 listingId, uint256 pricePerUnit) external {
        Listing storage l = _activeListing(listingId);
        if (msg.sender != l.seller) revert NotSeller(listingId);
        if (pricePerUnit == 0) revert InvalidPrice();
        l.pricePerUnit = pricePerUnit;
        emit PriceUpdated(listingId, pricePerUnit);
    }

    function cancel(uint256 listingId) external {
        Listing storage l = _activeListing(listingId);
        if (msg.sender != l.seller) revert NotSeller(listingId);
        l.active = false;
        emit Cancelled(listingId);
    }

    // ---------------------------------------------------------------------
    // Buyer
    // ---------------------------------------------------------------------

    /// @param maxPricePerUnit Protects the buyer from a price raise landing before their purchase.
    function buy(uint256 listingId, uint256 amount, uint256 maxPricePerUnit) external nonReentrant {
        Listing storage l = _activeListing(listingId);
        address seller = l.seller;
        if (msg.sender == seller) revert SelfPurchase();
        if (amount == 0 || amount > l.remaining) revert InvalidAmount();
        uint256 price = l.pricePerUnit;
        if (price > maxPricePerUnit) revert PriceAboveMax(price, maxPricePerUnit);

        AssetType assetType = l.assetType;
        uint256 tokenId = l.tokenId;
        if (!_sellerHolds(seller, assetType, tokenId, amount) || !_isApproved(seller, assetType, tokenId)) {
            revert ListingStale(listingId);
        }

        (uint256 total, uint256 fee) = quote(price, amount);

        // Effects
        l.remaining -= amount;
        if (l.remaining == 0) l.active = false;
        emit Purchased(listingId, msg.sender, seller, amount, total, fee);

        // Interactions
        sim.safeTransferFrom(msg.sender, seller, total - fee);
        if (fee > 0) sim.safeTransferFrom(msg.sender, treasury, fee);
        if (assetType == AssetType.Tree) {
            trees.safeTransferFrom(seller, msg.sender, tokenId);
        } else {
            harvestToken.safeTransferFrom(seller, msg.sender, tokenId, amount, "");
        }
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

    /// @notice Fee is rounded down; the seller receives `total - fee`, so buyer pays exactly `total`.
    function quote(uint256 pricePerUnit, uint256 amount) public view returns (uint256 total, uint256 fee) {
        total = pricePerUnit * amount;
        fee = total * feeBps / BPS_DENOMINATOR;
    }

    function getListing(uint256 listingId) external view returns (Listing memory) {
        if (listingId == 0 || listingId > listingCount) revert UnknownListing(listingId);
        return _listings[listingId];
    }

    // ---------------------------------------------------------------------
    // Internal
    // ---------------------------------------------------------------------

    function _activeListing(uint256 listingId) private view returns (Listing storage l) {
        if (listingId == 0 || listingId > listingCount) revert UnknownListing(listingId);
        l = _listings[listingId];
        if (!l.active) revert ListingInactive(listingId);
    }

    function _sellerHolds(address seller, AssetType assetType, uint256 tokenId, uint256 amount)
        private
        view
        returns (bool)
    {
        if (assetType == AssetType.Tree) {
            try trees.ownerOf(tokenId) returns (address owner) {
                return owner == seller;
            } catch {
                return false;
            }
        }
        return harvestToken.balanceOf(seller, tokenId) >= amount;
    }

    function _isApproved(address seller, AssetType assetType, uint256 tokenId) private view returns (bool) {
        if (assetType == AssetType.Tree) {
            return
                trees.isApprovedForAll(seller, address(this)) || trees.getApproved(tokenId) == address(this);
        }
        return harvestToken.isApprovedForAll(seller, address(this));
    }
}
