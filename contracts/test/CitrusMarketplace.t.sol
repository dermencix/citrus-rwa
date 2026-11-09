// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ReentrancyGuardTransient} from "@openzeppelin/contracts/utils/ReentrancyGuardTransient.sol";
import {IERC1155Receiver} from "@openzeppelin/contracts/token/ERC1155/IERC1155Receiver.sol";
import {CitrusTestBase} from "./utils/CitrusTestBase.sol";
import {CitrusMarketplace} from "../src/CitrusMarketplace.sol";
import {CitrusTreeNFT} from "../src/CitrusTreeNFT.sol";
import {MockSIM} from "../src/MockSIM.sol";
import {LotSpec} from "../src/interfaces/ICitrusHarvestToken.sol";

/// @dev Buyer contract that tries to re-enter `buy` from the ERC-1155 receive hook.
contract ReentrantBuyer is IERC1155Receiver {
    CitrusMarketplace internal immutable market;
    uint256 internal listingId;

    constructor(CitrusMarketplace market_, MockSIM sim_) {
        market = market_;
        sim_.approve(address(market_), type(uint256).max);
    }

    function attack(uint256 listingId_, uint256 amount, uint256 maxPrice) external {
        listingId = listingId_;
        market.buy(listingId_, amount, maxPrice, 0);
    }

    function onERC1155Received(address, address, uint256, uint256, bytes calldata) external returns (bytes4) {
        market.buy(listingId, 1, type(uint256).max, 0);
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

contract CitrusMarketplaceTest is CitrusTestBase {
    uint256 internal constant TREE_PRICE = 1_200 * SIM;
    uint256 internal constant PRICE_PER_GRAM = 25e15; // 25 SIM/kg

    address internal lotMinter = makeAddr("lotMinter");
    uint256 internal lotId;

    function setUp() public override {
        super.setUp();
        vm.startPrank(admin);
        harvest.grantRole(LOT_MANAGER_ROLE, lotMinter);
        harvest.grantRole(MINTER_ROLE, lotMinter);
        vm.stopPrank();

        vm.startPrank(lotMinter);
        lotId = harvest.getOrCreateLot(
            LotSpec({
                cropId: WASHINGTON,
                grade: GRADE_A,
                locationId: LOCATION_KUMLUCA,
                harvestWeek: 14,
                storageClass: COLD_STORAGE,
                expiryDay: 134
            })
        );
        harvest.mint(ayse, lotId, 51_429);
        vm.stopPrank();

        _mintTree(ayse, 42, WASHINGTON);

        vm.startPrank(ayse);
        trees.setApprovalForAll(address(market), true);
        harvest.setApprovalForAll(address(market), true);
        vm.stopPrank();

        vm.prank(buyer);
        sim.approve(address(market), type(uint256).max);
        vm.prank(mehmet);
        sim.approve(address(market), type(uint256).max);
    }

    function _listTree() internal returns (uint256) {
        vm.prank(ayse);
        return market.list(CitrusMarketplace.AssetType.Tree, 42, 1, TREE_PRICE, type(uint32).max);
    }

    function _listLot(uint256 grams) internal returns (uint256) {
        vm.prank(ayse);
        return
            market.list(CitrusMarketplace.AssetType.Harvest, lotId, grams, PRICE_PER_GRAM, type(uint32).max);
    }

    // ---------------------------------------------------------------------
    // Happy paths
    // ---------------------------------------------------------------------

    function test_BuyTree_SettlesAtomicallyWithFee() public {
        uint256 listingId = _listTree();
        uint256 ayseBefore = sim.balanceOf(ayse);
        uint256 buyerBefore = sim.balanceOf(buyer);

        vm.prank(buyer);
        market.buy(listingId, 1, TREE_PRICE, 0);

        assertEq(trees.ownerOf(42), buyer);
        assertEq(sim.balanceOf(buyer), buyerBefore - TREE_PRICE);
        assertEq(sim.balanceOf(ayse), ayseBefore + 1_188 * SIM);
        assertEq(sim.balanceOf(treasury), 12 * SIM);
        assertFalse(market.getListing(listingId).active);
    }

    function test_BuyLot_PartialFills() public {
        uint256 listingId = _listLot(30_000);

        vm.prank(buyer);
        market.buy(listingId, 10_000, PRICE_PER_GRAM, 0);
        vm.prank(mehmet);
        market.buy(listingId, 20_000, PRICE_PER_GRAM, 0);

        assertEq(harvest.balanceOf(buyer, lotId), 10_000);
        assertEq(harvest.balanceOf(mehmet, lotId), 20_000);
        assertEq(harvest.balanceOf(ayse, lotId), 21_429);
        // 30 kg * 25 SIM/kg = 750 SIM, 1% fee
        assertEq(sim.balanceOf(treasury), 7.5 ether);
        assertEq(sim.balanceOf(ayse), 10_000 * SIM + 742.5 ether);

        CitrusMarketplace.Listing memory l = market.getListing(listingId);
        assertEq(l.remaining, 0);
        assertFalse(l.active);
    }

    // ---------------------------------------------------------------------
    // Protection
    // ---------------------------------------------------------------------

    function test_Buy_RevertsWhenPriceRaisedAboveMax() public {
        uint256 listingId = _listTree();
        vm.prank(ayse);
        market.updatePrice(listingId, 2 * TREE_PRICE);

        vm.prank(buyer);
        vm.expectRevert(
            abi.encodeWithSelector(CitrusMarketplace.PriceAboveMax.selector, 2 * TREE_PRICE, TREE_PRICE)
        );
        market.buy(listingId, 1, TREE_PRICE, 0);
    }

    function test_Buy_RevertsOnStaleListing() public {
        uint256 listingId = _listLot(30_000);
        vm.prank(ayse);
        harvest.safeTransferFrom(ayse, mehmet, lotId, 51_429, "");

        vm.prank(buyer);
        vm.expectRevert(abi.encodeWithSelector(CitrusMarketplace.ListingStale.selector, listingId));
        market.buy(listingId, 1, PRICE_PER_GRAM, 0);
    }

    function test_Buy_RevertsWhenApprovalRevoked() public {
        uint256 listingId = _listTree();
        vm.prank(ayse);
        trees.setApprovalForAll(address(market), false);

        vm.prank(buyer);
        vm.expectRevert(abi.encodeWithSelector(CitrusMarketplace.ListingStale.selector, listingId));
        market.buy(listingId, 1, TREE_PRICE, 0);
    }

    function test_Buy_RevertsForSelfPurchaseAndBadAmount() public {
        uint256 listingId = _listLot(100);

        vm.prank(ayse);
        vm.expectRevert(CitrusMarketplace.SelfPurchase.selector);
        market.buy(listingId, 1, PRICE_PER_GRAM, 0);

        vm.prank(buyer);
        vm.expectRevert(CitrusMarketplace.InvalidAmount.selector);
        market.buy(listingId, 101, PRICE_PER_GRAM, 0);

        vm.prank(buyer);
        vm.expectRevert(CitrusMarketplace.InvalidAmount.selector);
        market.buy(listingId, 0, PRICE_PER_GRAM, 0);
    }

    function test_Buy_RevertsWhileTreeCropIsFrozen() public {
        uint256 listingId = _listTree();
        uint256 seasonId = _openSeason(WASHINGTON);
        vm.prank(admin);
        seasons.beginSnapshot(seasonId);

        // Even a buyer who saw the snapshot start cannot buy until it is finalized.
        vm.prank(buyer);
        vm.expectRevert(abi.encodeWithSelector(CitrusTreeNFT.CropTransfersFrozen.selector, 42, WASHINGTON));
        market.buy(listingId, 1, TREE_PRICE, 1);
        assertEq(sim.balanceOf(treasury), 0, "payment must roll back");
    }

    function test_Buy_ExpiredLotReverts() public {
        uint256 listingId = _listLot(100);
        _advanceTo(135);
        vm.prank(buyer);
        vm.expectRevert(); // LotExpired from the token
        market.buy(listingId, 100, PRICE_PER_GRAM, 0);
    }

    function test_Buy_BlocksReentrancy() public {
        uint256 listingId = _listLot(100);
        ReentrantBuyer attacker = new ReentrantBuyer(market, sim);
        vm.prank(admin);
        sim.mint(address(attacker), 100 * SIM, "test");

        vm.expectRevert(ReentrancyGuardTransient.ReentrancyGuardReentrantCall.selector);
        attacker.attack(listingId, 1, PRICE_PER_GRAM);
    }

    // ---------------------------------------------------------------------
    // Listing lifetime (ADR-0010)
    // ---------------------------------------------------------------------

    function test_TreeListing_EndsForGoodWhenTheTreeLeavesAndComesBack() public {
        uint256 listingId = _listTree();
        vm.prank(ayse);
        trees.transferFrom(ayse, mehmet, 42);
        vm.prank(mehmet);
        trees.transferFrom(mehmet, ayse, 42);
        assertEq(trees.transferCount(42), 2);

        vm.prank(buyer);
        vm.expectRevert(abi.encodeWithSelector(CitrusMarketplace.ListingInvalidated.selector, listingId));
        market.buy(listingId, 1, TREE_PRICE, 0);

        // A fresh listing after the round trip is valid.
        uint256 fresh = _listTree();
        assertEq(market.getListing(fresh).treeTransfers, 2);
        vm.prank(buyer);
        market.buy(fresh, 1, TREE_PRICE, 0);
        assertEq(trees.ownerOf(42), buyer);
    }

    function test_TreeListing_SecondListingDiesWithTheFirstSale() public {
        uint256 first = _listTree();
        uint256 second = _listTree();
        vm.prank(buyer);
        market.buy(first, 1, TREE_PRICE, 0);
        vm.prank(buyer);
        trees.transferFrom(buyer, ayse, 42); // back to the seller of the second listing

        vm.prank(mehmet);
        vm.expectRevert(abi.encodeWithSelector(CitrusMarketplace.ListingInvalidated.selector, second));
        market.buy(second, 1, TREE_PRICE, 0);
    }

    function test_Listing_ExpiresAfterValidUntilDay() public {
        vm.prank(ayse);
        uint256 listingId =
            market.list(CitrusMarketplace.AssetType.Harvest, lotId, 10_000, PRICE_PER_GRAM, 20);
        _advanceTo(20);
        vm.prank(buyer);
        market.buy(listingId, 1_000, PRICE_PER_GRAM, 0); // the last day is inclusive

        _advanceTo(21);
        vm.prank(buyer);
        vm.expectRevert(abi.encodeWithSelector(CitrusMarketplace.ListingExpired.selector, listingId, 20, 21));
        market.buy(listingId, 1_000, PRICE_PER_GRAM, 0);
    }

    function test_List_RevertsForAPastValidUntilDay() public {
        _advanceTo(10);
        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusMarketplace.InvalidValidUntil.selector, 9, 10));
        market.list(CitrusMarketplace.AssetType.Harvest, lotId, 1_000, PRICE_PER_GRAM, 9);
    }

    function test_IncrementEpoch_InvalidatesOlderListingsOnly() public {
        uint256 lotListing = _listLot(10_000);
        uint256 treeListing = _listTree();

        vm.expectEmit(true, false, false, true, address(market));
        emit CitrusMarketplace.SellerEpochIncremented(ayse, 1);
        vm.prank(ayse);
        market.incrementEpoch();
        assertEq(market.sellerEpoch(ayse), 1);

        vm.startPrank(buyer);
        vm.expectRevert(abi.encodeWithSelector(CitrusMarketplace.ListingInvalidated.selector, lotListing));
        market.buy(lotListing, 1_000, PRICE_PER_GRAM, 0);
        vm.expectRevert(abi.encodeWithSelector(CitrusMarketplace.ListingInvalidated.selector, treeListing));
        market.buy(treeListing, 1, TREE_PRICE, 0);
        vm.stopPrank();

        // Revoke and re-grant approval, then list again: only the new listing sells.
        vm.startPrank(ayse);
        harvest.setApprovalForAll(address(market), false);
        harvest.setApprovalForAll(address(market), true);
        vm.stopPrank();
        uint256 fresh = _listLot(10_000);
        assertEq(market.getListing(fresh).epoch, 1);
        vm.prank(buyer);
        market.buy(fresh, 1_000, PRICE_PER_GRAM, 0);

        // Another seller's listings are untouched.
        assertEq(market.sellerEpoch(mehmet), 0);
    }

    function test_Listed_RecordsLifetimeFields() public {
        vm.expectEmit(true, true, true, true, address(market));
        emit CitrusMarketplace.Listed(1, ayse, CitrusMarketplace.AssetType.Tree, 42, 1, TREE_PRICE, 300, 0, 0);
        vm.prank(ayse);
        market.list(CitrusMarketplace.AssetType.Tree, 42, 1, TREE_PRICE, 300);
    }

    // ---------------------------------------------------------------------
    // Season rights the buyer saw (§4.4)
    // ---------------------------------------------------------------------

    function test_BuyTree_RevertsWhenASnapshotStartedSinceTheBuyerLooked() public {
        uint256 listingId = _listTree();
        assertEq(trees.snapshotCount(WASHINGTON), 0); // what the buyer saw: the season right is included

        uint256 seasonId = _openSeason(WASHINGTON);
        _snapshot(seasonId, _ids(42)); // freezes, records Ayse, unfreezes
        assertEq(trees.snapshotCount(WASHINGTON), 1);

        vm.prank(buyer);
        vm.expectRevert(
            abi.encodeWithSelector(CitrusMarketplace.SeasonRightsChanged.selector, listingId, 0, 1)
        );
        market.buy(listingId, 1, TREE_PRICE, 0);

        // Knowingly buying without this season's right works and the right stays with Ayse.
        vm.prank(buyer);
        market.buy(listingId, 1, TREE_PRICE, 1);
        assertEq(trees.ownerOf(42), buyer);
        assertEq(seasons.getTreeSeason(seasonId, 42).beneficiary, ayse);
    }

    function test_BuyLot_IgnoresExpectedSnapshots() public {
        uint256 listingId = _listLot(10_000);
        vm.prank(buyer);
        market.buy(listingId, 1_000, PRICE_PER_GRAM, 7);
        assertEq(harvest.balanceOf(buyer, lotId), 1_000);
    }

    function test_SnapshotCount_CountsFreezesOnly() public {
        vm.startPrank(address(seasons));
        trees.setCropFrozen(VALENCIA, true);
        trees.setCropFrozen(VALENCIA, false);
        trees.setCropFrozen(VALENCIA, true);
        vm.stopPrank();
        assertEq(trees.snapshotCount(VALENCIA), 2);
        assertEq(trees.snapshotCount(WASHINGTON), 0);
    }

    // ---------------------------------------------------------------------
    // Listing management
    // ---------------------------------------------------------------------

    function test_List_RevertsWithoutOwnershipOrApproval() public {
        vm.prank(mehmet);
        vm.expectRevert(CitrusMarketplace.NotAssetOwner.selector);
        market.list(CitrusMarketplace.AssetType.Tree, 42, 1, TREE_PRICE, type(uint32).max);

        vm.prank(ayse);
        harvest.setApprovalForAll(address(market), false);
        vm.prank(ayse);
        vm.expectRevert(CitrusMarketplace.MarketplaceNotApproved.selector);
        market.list(CitrusMarketplace.AssetType.Harvest, lotId, 1, PRICE_PER_GRAM, type(uint32).max);

        vm.prank(ayse);
        vm.expectRevert(CitrusMarketplace.InvalidAmount.selector);
        market.list(CitrusMarketplace.AssetType.Tree, 42, 2, TREE_PRICE, type(uint32).max);
    }

    function test_Cancel_OnlySellerThenInactive() public {
        uint256 listingId = _listTree();

        vm.prank(buyer);
        vm.expectRevert(abi.encodeWithSelector(CitrusMarketplace.NotSeller.selector, listingId));
        market.cancel(listingId);

        vm.prank(ayse);
        market.cancel(listingId);

        vm.prank(buyer);
        vm.expectRevert(abi.encodeWithSelector(CitrusMarketplace.ListingInactive.selector, listingId));
        market.buy(listingId, 1, TREE_PRICE, 0);
    }

    function test_SetFee_AdminOnlyAndCapped() public {
        vm.prank(ayse);
        _expectUnauthorized(ayse, DEFAULT_ADMIN_ROLE);
        market.setFeeBps(50);

        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(CitrusMarketplace.InvalidFee.selector, 1_001));
        market.setFeeBps(1_001);

        vm.prank(admin);
        market.setFeeBps(0);
        assertEq(market.feeBps(), 0);
    }

    // ---------------------------------------------------------------------
    // Fuzz: buyer pays exactly seller proceeds + fee
    // ---------------------------------------------------------------------

    function testFuzz_Buy_ConservesPayment(uint256 grams, uint256 pricePerGram, uint16 feeBps) public {
        grams = bound(grams, 1, 51_429);
        pricePerGram = bound(pricePerGram, 1, 1e17);
        feeBps = uint16(bound(feeBps, 0, 1_000));
        vm.prank(admin);
        market.setFeeBps(feeBps);

        vm.prank(ayse);
        uint256 listingId =
            market.list(CitrusMarketplace.AssetType.Harvest, lotId, grams, pricePerGram, type(uint32).max);

        uint256 buyerBefore = sim.balanceOf(buyer);
        uint256 sellerBefore = sim.balanceOf(ayse);
        vm.prank(buyer);
        market.buy(listingId, grams, pricePerGram, 0);

        uint256 paid = buyerBefore - sim.balanceOf(buyer);
        uint256 received = sim.balanceOf(ayse) - sellerBefore;
        uint256 fee = sim.balanceOf(treasury);
        assertEq(paid, grams * pricePerGram);
        assertEq(paid, received + fee);
        assertEq(fee, paid * feeBps / 10_000);
        assertEq(sim.balanceOf(address(market)), 0);
    }
}
