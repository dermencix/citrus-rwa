// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC721} from "@openzeppelin/contracts/token/ERC721/ERC721.sol";
import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {Strings} from "@openzeppelin/contracts/utils/Strings.sol";
import {ICitrusTreeNFT} from "./interfaces/ICitrusTreeNFT.sol";

/// @title CitrusTreeNFT
/// @notice ERC-721 digital twin of a simulated tree. Token id equals the tree id (42 = TREE-0042).
///         Transfers of a crop can be frozen by the season manager while a season snapshot is taken.
contract CitrusTreeNFT is ICitrusTreeNFT, ERC721, AccessControl {
    using Strings for uint256;

    bytes32 public constant MINTER_ROLE = keccak256("MINTER_ROLE");
    bytes32 public constant SEASON_MANAGER_ROLE = keccak256("SEASON_MANAGER_ROLE");

    mapping(uint256 treeId => uint16 cropId) public override cropOf;
    mapping(uint16 cropId => uint32 count) public override treeCountByCrop;
    mapping(uint16 cropId => bool frozen) public cropFrozen;
    /// @notice Owner-to-owner transfers of a tree so far; a marketplace listing is valid only while
    ///         this is unchanged since it was listed (mints do not count).
    mapping(uint256 treeId => uint64 count) public override transferCount;
    /// @notice Season snapshots started for a crop so far (each freezes its trees). A tree buyer
    ///         passes the number they saw, so a snapshot landing first stops the purchase.
    mapping(uint16 cropId => uint32 count) public override snapshotCount;

    string private _baseTokenURI;

    event TreeMinted(address indexed to, uint256 indexed treeId, uint16 indexed cropId);
    event CropFrozenSet(uint16 indexed cropId, bool frozen);
    event BaseURISet(string baseURI);

    error InvalidCrop();
    error ZeroAddress();
    error CropTransfersFrozen(uint256 treeId, uint16 cropId);

    constructor(address admin, string memory baseURI_) ERC721("Citrus Tree", "TREE") {
        if (admin == address(0)) revert ZeroAddress();
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(MINTER_ROLE, admin);
        _baseTokenURI = baseURI_;
    }

    function mint(address to, uint256 treeId, uint16 cropId) external onlyRole(MINTER_ROLE) {
        if (cropId == 0) revert InvalidCrop();
        // A season snapshot counts the trees of a crop when it starts; new trees must not change that count.
        if (cropFrozen[cropId]) revert CropTransfersFrozen(treeId, cropId);
        cropOf[treeId] = cropId;
        treeCountByCrop[cropId] += 1;
        emit TreeMinted(to, treeId, cropId);
        _safeMint(to, treeId);
    }

    function setCropFrozen(uint16 cropId, bool frozen) external override onlyRole(SEASON_MANAGER_ROLE) {
        cropFrozen[cropId] = frozen;
        if (frozen) ++snapshotCount[cropId];
        emit CropFrozenSet(cropId, frozen);
    }

    function setBaseURI(string calldata baseURI_) external onlyRole(DEFAULT_ADMIN_ROLE) {
        _baseTokenURI = baseURI_;
        emit BaseURISet(baseURI_);
    }

    function ownerOf(uint256 treeId) public view override(ERC721, ICitrusTreeNFT) returns (address) {
        return super.ownerOf(treeId);
    }

    function tokenURI(uint256 treeId) public view override returns (string memory) {
        _requireOwned(treeId);
        string memory base = _baseTokenURI;
        return bytes(base).length == 0 ? "" : string.concat(base, treeId.toString(), ".json");
    }

    function supportsInterface(bytes4 interfaceId)
        public
        view
        override(ERC721, AccessControl)
        returns (bool)
    {
        return super.supportsInterface(interfaceId);
    }

    function _update(address to, uint256 treeId, address auth) internal override returns (address) {
        address from = _ownerOf(treeId);
        if (from != address(0) && to != address(0)) {
            uint16 cropId = cropOf[treeId];
            if (cropFrozen[cropId]) revert CropTransfersFrozen(treeId, cropId);
            ++transferCount[treeId];
        }
        return super._update(to, treeId, auth);
    }
}
