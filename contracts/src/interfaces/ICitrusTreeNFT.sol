// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

interface ICitrusTreeNFT {
    function ownerOf(uint256 treeId) external view returns (address);
    function cropOf(uint256 treeId) external view returns (uint16);
    function treeCountByCrop(uint16 cropId) external view returns (uint32);
    function setCropFrozen(uint16 cropId, bool frozen) external;
    function transferCount(uint256 treeId) external view returns (uint64);
    function snapshotCount(uint16 cropId) external view returns (uint32);
}
