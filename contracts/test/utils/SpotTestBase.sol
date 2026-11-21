// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {CitrusTestBase} from "./CitrusTestBase.sol";
import {CitrusSpotSettlement} from "../../src/CitrusSpotSettlement.sol";
import {LotSpec} from "../../src/interfaces/ICitrusHarvestToken.sol";

/// @notice The full system plus the spot settlement contract, one active lot, a seller holding it and a
///         bidder holding SIM, both approved and both with known keys for EIP-712 signatures.
abstract contract SpotTestBase is CitrusTestBase {
    bytes32 internal constant SETTLER_ROLE = keccak256("SETTLER_ROLE");
    uint8 internal constant BUY = 0;
    uint8 internal constant SELL = 1;
    uint256 internal constant TICK = 1e13;
    uint256 internal constant PRICE = 25e15; // 25 SIM/kg
    uint32 internal constant LOT_EXPIRY = 130;
    uint256 internal constant SELLER_GRAMS = 1_000_000; // 1 t
    uint256 internal constant BIDDER_SIM = 10_000_000 * SIM;

    CitrusSpotSettlement internal spot;
    address internal settler = makeAddr("settler");
    address internal lotMinter = makeAddr("lotMinter");
    uint256 internal lotId;

    address internal seller;
    uint256 internal sellerKey;
    address internal bidder;
    uint256 internal bidderKey;
    mapping(address trader => uint256 key) internal keyOf;

    function setUp() public virtual override {
        super.setUp();
        (seller, sellerKey) = makeAddrAndKey("seller");
        (bidder, bidderKey) = makeAddrAndKey("bidder");
        keyOf[seller] = sellerKey;
        keyOf[bidder] = bidderKey;

        vm.startPrank(admin);
        spot = new CitrusSpotSettlement(admin, clock, sim, harvest, treasury, FEE_BPS);
        spot.grantRole(SETTLER_ROLE, settler);
        harvest.grantRole(LOT_MANAGER_ROLE, lotMinter);
        harvest.grantRole(MINTER_ROLE, lotMinter);
        sim.mint(bidder, BIDDER_SIM, "test");
        vm.stopPrank();
        vm.label(address(spot), "SpotSettlement");

        lotId = _newLot(LOT_EXPIRY, seller, SELLER_GRAMS);
        _approveAll(seller);
        _approveAll(bidder);
    }

    // ---------------------------------------------------------------------
    // Helpers
    // ---------------------------------------------------------------------

    function _newLot(uint32 expiryDay, address holder, uint256 grams) internal returns (uint256 id) {
        vm.startPrank(lotMinter);
        id = harvest.getOrCreateLot(
            LotSpec({
                cropId: WASHINGTON,
                grade: GRADE_A,
                locationId: LOCATION_KUMLUCA,
                harvestWeek: expiryDay, // distinct key per expiry
                storageClass: COLD_STORAGE,
                expiryDay: expiryDay
            })
        );
        harvest.mint(holder, id, grams);
        vm.stopPrank();
    }

    function _approveAll(address trader) internal {
        vm.startPrank(trader);
        harvest.setApprovalForAll(address(spot), true);
        sim.approve(address(spot), type(uint256).max);
        vm.stopPrank();
    }

    function _order(address trader, uint8 side, uint256 amount, uint256 price, uint256 salt)
        internal
        view
        returns (CitrusSpotSettlement.Order memory)
    {
        return CitrusSpotSettlement.Order({
            trader: trader,
            side: side,
            lotId: lotId,
            amount: amount,
            pricePerGram: price,
            validUntilDay: type(uint32).max,
            epoch: spot.epoch(trader),
            salt: salt,
            postOnly: false
        });
    }

    function _sign(CitrusSpotSettlement.Order memory o, uint256 key) internal view returns (bytes memory) {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(key, spot.hashOrder(o));
        return abi.encodePacked(r, s, v);
    }

    function _fill(
        CitrusSpotSettlement.Order memory maker,
        CitrusSpotSettlement.Order memory taker,
        uint256 amount
    ) internal view returns (CitrusSpotSettlement.Fill memory) {
        return CitrusSpotSettlement.Fill({
            maker: maker,
            makerSignature: _sign(maker, keyOf[maker.trader]),
            taker: taker,
            takerSignature: _sign(taker, keyOf[taker.trader]),
            amount: amount
        });
    }

    function _one(CitrusSpotSettlement.Fill memory f)
        internal
        pure
        returns (CitrusSpotSettlement.Fill[] memory fills)
    {
        fills = new CitrusSpotSettlement.Fill[](1);
        fills[0] = f;
    }

    function _settle(CitrusSpotSettlement.Fill memory f) internal returns (bool) {
        vm.prank(settler);
        return spot.settle(_one(f))[0];
    }
}
