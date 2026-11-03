// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {CitrusTestBase} from "./utils/CitrusTestBase.sol";
import {CitrusHarvestToken} from "../src/CitrusHarvestToken.sol";
import {LotSpec, LotStatus} from "../src/interfaces/ICitrusHarvestToken.sol";

contract CitrusHarvestTokenTest is CitrusTestBase {
    address internal lotManager = makeAddr("lotManager");

    function setUp() public override {
        super.setUp();
        vm.startPrank(admin);
        harvest.grantRole(LOT_MANAGER_ROLE, lotManager);
        harvest.grantRole(MINTER_ROLE, lotManager);
        vm.stopPrank();
    }

    function _spec(uint32 expiryDay) internal pure returns (LotSpec memory) {
        return LotSpec({
            cropId: WASHINGTON,
            grade: GRADE_A,
            locationId: LOCATION_KUMLUCA,
            harvestWeek: 13,
            storageClass: COLD_STORAGE,
            expiryDay: expiryDay
        });
    }

    function _createLot(uint32 expiryDay) internal returns (uint256 lotId) {
        vm.prank(lotManager);
        lotId = harvest.getOrCreateLot(_spec(expiryDay));
    }

    function test_GetOrCreateLot_SameSpecSameLot() public {
        uint256 a = _createLot(130);
        uint256 b = _createLot(130);
        uint256 c = _createLot(131);
        assertEq(a, 1);
        assertEq(b, a);
        assertEq(c, 2);
        assertEq(harvest.lotSpec(a).expiryDay, 130);
    }

    function test_GetOrCreateLot_RevertsForInvalidSpec() public {
        LotSpec memory spec = _spec(130);
        spec.grade = 0;
        vm.prank(lotManager);
        vm.expectRevert(CitrusHarvestToken.InvalidLotSpec.selector);
        harvest.getOrCreateLot(spec);
    }

    function test_GetOrCreateLot_RevertsForNonManager() public {
        LotSpec memory spec = _spec(130);
        vm.prank(ayse);
        _expectUnauthorized(ayse, LOT_MANAGER_ROLE);
        harvest.getOrCreateLot(spec);
    }

    function test_Mint_RevertsForNonMinterAndUnknownLot() public {
        uint256 lotId = _createLot(130);
        vm.prank(ayse);
        _expectUnauthorized(ayse, MINTER_ROLE);
        harvest.mint(ayse, lotId, 1);

        vm.prank(lotManager);
        vm.expectRevert(abi.encodeWithSelector(CitrusHarvestToken.UnknownLot.selector, 99));
        harvest.mint(ayse, 99, 1);
    }

    function test_Expiry_BlocksTransferAndMintButAllowsBurn() public {
        uint256 lotId = _createLot(130);
        vm.prank(lotManager);
        harvest.mint(ayse, lotId, 1_000);
        assertEq(uint256(harvest.lotStatus(lotId)), uint256(LotStatus.Active));

        // Last valid day: transfers still work.
        _advanceTo(130);
        vm.prank(ayse);
        harvest.safeTransferFrom(ayse, mehmet, lotId, 100, "");

        _advanceTo(131);
        assertTrue(harvest.isExpired(lotId));
        assertEq(uint256(harvest.lotStatus(lotId)), uint256(LotStatus.Expired));

        vm.prank(ayse);
        vm.expectRevert(abi.encodeWithSelector(CitrusHarvestToken.LotExpired.selector, lotId, 130, 131));
        harvest.safeTransferFrom(ayse, mehmet, lotId, 100, "");

        vm.prank(lotManager);
        vm.expectRevert(abi.encodeWithSelector(CitrusHarvestToken.LotExpired.selector, lotId, 130, 131));
        harvest.mint(ayse, lotId, 1);

        vm.prank(ayse);
        harvest.burn(ayse, lotId, 900);
        vm.prank(mehmet);
        harvest.burn(mehmet, lotId, 100);
        assertEq(harvest.totalSupply(lotId), 0);
        assertEq(uint256(harvest.lotStatus(lotId)), uint256(LotStatus.Closed));
    }

    function test_LotStatus_NoneForUnknownLot() public view {
        assertEq(uint256(harvest.lotStatus(0)), uint256(LotStatus.None));
        assertEq(uint256(harvest.lotStatus(5)), uint256(LotStatus.None));
    }
}
