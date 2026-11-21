// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {SpotTestBase} from "./utils/SpotTestBase.sol";
import {CitrusSpotSettlement} from "../src/CitrusSpotSettlement.sol";

/// @notice The shared EIP-712 vector (`test/vectors/spot_order.json`), also checked in Python and TS:
///         the contract at the vector's address and chain id hashes the vector's order to its digest,
///         Foundry signs it to the same bytes, and the signature settles a fill.
contract SpotOrderVectorTest is SpotTestBase {
    bytes32 internal constant DOMAIN_TYPEHASH =
        keccak256("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)");

    string internal json;
    CitrusSpotSettlement.Order internal order;

    function setUp() public override {
        super.setUp();
        json = vm.readFile("test/vectors/spot_order.json");
        address at = vm.parseJsonAddress(json, ".domain.verifyingContract");
        vm.chainId(_uint(".domain.chainId"));
        deployCodeTo(
            "CitrusSpotSettlement.sol:CitrusSpotSettlement",
            abi.encode(admin, clock, sim, harvest, treasury, FEE_BPS),
            at
        );
        spot = CitrusSpotSettlement(at);
        vm.prank(admin);
        spot.grantRole(SETTLER_ROLE, settler);

        order = CitrusSpotSettlement.Order({
            trader: vm.parseJsonAddress(json, ".order.trader"),
            side: uint8(_uint(".order.side")),
            lotId: _uint(".order.lotId"),
            amount: _uint(".order.amount"),
            pricePerGram: _uint(".order.pricePerGram"),
            validUntilDay: uint32(_uint(".order.validUntilDay")),
            epoch: uint64(_uint(".order.epoch")),
            salt: _uint(".order.salt"),
            postOnly: vm.parseJsonBool(json, ".order.postOnly")
        });
    }

    function _uint(string memory key) internal view returns (uint256) {
        return vm.parseUint(vm.parseJsonString(json, key));
    }

    function test_Vector_HashesMatch() public view {
        assertEq(spot.ORDER_TYPEHASH(), vm.parseJsonBytes32(json, ".typeHash"));
        bytes32 domainSeparator = keccak256(
            abi.encode(
                DOMAIN_TYPEHASH,
                keccak256(bytes(vm.parseJsonString(json, ".domain.name"))),
                keccak256(bytes(vm.parseJsonString(json, ".domain.version"))),
                block.chainid,
                address(spot)
            )
        );
        assertEq(domainSeparator, vm.parseJsonBytes32(json, ".domainSeparator"));
        bytes32 structHash = keccak256(
            abi.encode(
                spot.ORDER_TYPEHASH(),
                order.trader,
                order.side,
                order.lotId,
                order.amount,
                order.pricePerGram,
                order.validUntilDay,
                order.epoch,
                order.salt,
                order.postOnly
            )
        );
        assertEq(structHash, vm.parseJsonBytes32(json, ".structHash"));
        assertEq(spot.hashOrder(order), vm.parseJsonBytes32(json, ".digest"));
    }

    function test_Vector_SignatureIsDeterministicAndRecovers() public view {
        uint256 key = vm.deriveKey(vm.parseJsonString(json, ".mnemonic"), uint32(_uint(".traderIndex")));
        assertEq(vm.addr(key), order.trader);
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(key, spot.hashOrder(order));
        assertEq(abi.encodePacked(r, s, v), vm.parseJsonBytes(json, ".signature"));
    }

    function test_Vector_SignatureSettles() public {
        address trader = order.trader;
        vm.prank(lotMinter);
        harvest.mint(trader, order.lotId, order.amount);
        vm.prank(trader);
        harvest.setApprovalForAll(address(spot), true);
        _approveAll(bidder);

        CitrusSpotSettlement.Order memory bid = _order(bidder, BUY, order.amount, order.pricePerGram, 1);
        CitrusSpotSettlement.Fill memory f = CitrusSpotSettlement.Fill({
            maker: order,
            makerSignature: vm.parseJsonBytes(json, ".signature"),
            taker: bid,
            takerSignature: _sign(bid, bidderKey),
            amount: order.amount
        });
        assertTrue(_settle(f));
        assertEq(harvest.balanceOf(bidder, order.lotId), order.amount);
    }
}
