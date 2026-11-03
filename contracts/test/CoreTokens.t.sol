// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IERC721Errors} from "@openzeppelin/contracts/interfaces/draft-IERC6093.sol";
import {CitrusTestBase} from "./utils/CitrusTestBase.sol";
import {SimClock} from "../src/SimClock.sol";
import {CitrusTreeNFT} from "../src/CitrusTreeNFT.sol";

contract SimClockTest is CitrusTestBase {
    function test_AdvanceTo_MovesForward() public {
        _advanceTo(5);
        assertEq(clock.today(), 5);
    }

    function test_AdvanceTo_RevertsWhenNotForward() public {
        _advanceTo(5);
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(SimClock.DayNotInFuture.selector, 5, 5));
        clock.advanceTo(5);
    }

    function test_AdvanceTo_RevertsForNonKeeper() public {
        vm.prank(ayse);
        _expectUnauthorized(ayse, CLOCK_KEEPER_ROLE);
        clock.advanceTo(1);
    }

    function testFuzz_ClockNeverDecreases(uint32 a, uint32 b) public {
        a = uint32(bound(a, 1, type(uint32).max - 1));
        _advanceTo(a);
        vm.prank(admin);
        if (b <= a) vm.expectRevert();
        clock.advanceTo(b);
        assertGe(clock.today(), a);
    }
}

contract MockSIMTest is CitrusTestBase {
    function test_Mint_ByMinter() public {
        vm.prank(admin);
        sim.mint(treasury, 5 * SIM, "hal budget");
        assertEq(sim.balanceOf(treasury), 5 * SIM);
    }

    function test_Mint_RevertsForNonMinter() public {
        vm.prank(ayse);
        _expectUnauthorized(ayse, MINTER_ROLE);
        sim.mint(ayse, 1, "free money");
    }
}

contract CitrusTreeNFTTest is CitrusTestBase {
    function test_Mint_SetsOwnerCropAndCount() public {
        _mintTree(producer, 42, WASHINGTON);
        assertEq(trees.ownerOf(42), producer);
        assertEq(trees.cropOf(42), WASHINGTON);
        assertEq(trees.treeCountByCrop(WASHINGTON), 1);
        assertEq(trees.tokenURI(42), "http://localhost:8000/metadata/v1/trees/42.json");
    }

    function test_Mint_RevertsOnDuplicateTree() public {
        _mintTree(producer, 42, WASHINGTON);
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(IERC721Errors.ERC721InvalidSender.selector, address(0)));
        trees.mint(producer, 42, WASHINGTON);
        assertEq(trees.treeCountByCrop(WASHINGTON), 1);
    }

    function test_Mint_RevertsForZeroCrop() public {
        vm.prank(admin);
        vm.expectRevert(CitrusTreeNFT.InvalidCrop.selector);
        trees.mint(producer, 1, 0);
    }

    function test_Mint_RevertsForNonMinter() public {
        vm.prank(producer);
        _expectUnauthorized(producer, MINTER_ROLE);
        trees.mint(producer, 1, WASHINGTON);
    }

    function test_Freeze_BlocksTransfersAndMintsOfThatCropOnly() public {
        _mintTree(producer, 1, WASHINGTON);
        _mintTree(producer, 2, VALENCIA);

        vm.prank(address(seasons));
        trees.setCropFrozen(WASHINGTON, true);

        vm.prank(producer);
        vm.expectRevert(abi.encodeWithSelector(CitrusTreeNFT.CropTransfersFrozen.selector, 1, WASHINGTON));
        trees.transferFrom(producer, ayse, 1);

        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(CitrusTreeNFT.CropTransfersFrozen.selector, 3, WASHINGTON));
        trees.mint(producer, 3, WASHINGTON);

        // Other crops are unaffected.
        vm.prank(producer);
        trees.transferFrom(producer, ayse, 2);
        assertEq(trees.ownerOf(2), ayse);

        vm.prank(address(seasons));
        trees.setCropFrozen(WASHINGTON, false);
        vm.prank(producer);
        trees.transferFrom(producer, ayse, 1);
        assertEq(trees.ownerOf(1), ayse);
    }

    function test_SetCropFrozen_RevertsForNonSeasonManager() public {
        vm.prank(admin);
        _expectUnauthorized(admin, SEASON_MANAGER_ROLE);
        trees.setCropFrozen(WASHINGTON, true);
    }
}
