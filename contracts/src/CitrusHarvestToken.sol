// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC1155} from "@openzeppelin/contracts/token/ERC1155/ERC1155.sol";
import {ERC1155Supply} from "@openzeppelin/contracts/token/ERC1155/extensions/ERC1155Supply.sol";
import {ERC1155Burnable} from "@openzeppelin/contracts/token/ERC1155/extensions/ERC1155Burnable.sol";
import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ISimClock} from "./interfaces/ISimClock.sol";
import {ICitrusHarvestToken, LotSpec, LotStatus} from "./interfaces/ICitrusHarvestToken.sol";

/// @title CitrusHarvestToken
/// @notice ERC-1155 standard produce lots. 1 unit = 1 gram. Lots expire lazily against SimClock:
///         after expiry, transfers and mints revert but burns stay allowed.
contract CitrusHarvestToken is ICitrusHarvestToken, ERC1155Supply, ERC1155Burnable, AccessControl {
    bytes32 public constant MINTER_ROLE = keccak256("MINTER_ROLE");
    bytes32 public constant LOT_MANAGER_ROLE = keccak256("LOT_MANAGER_ROLE");

    ISimClock public immutable clock;

    uint256 public lotCount;
    mapping(bytes32 lotKey => uint256 lotId) public lotIdByKey;
    mapping(uint256 lotId => LotSpec spec) private _lots;

    event LotCreated(uint256 indexed lotId, bytes32 indexed lotKey, LotSpec spec);

    error UnknownLot(uint256 lotId);
    error ZeroAddress();
    error InvalidLotSpec();
    error LotExpired(uint256 lotId, uint32 expiryDay, uint32 today);

    constructor(address admin, ISimClock clock_, string memory uri_) ERC1155(uri_) {
        if (admin == address(0) || address(clock_) == address(0)) revert ZeroAddress();
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        clock = clock_;
    }

    /// @notice Returns the lot id for `spec`, creating it on first use.
    function getOrCreateLot(LotSpec calldata spec)
        external
        override
        onlyRole(LOT_MANAGER_ROLE)
        returns (uint256 lotId)
    {
        if (spec.cropId == 0 || spec.grade == 0) revert InvalidLotSpec();
        bytes32 key = lotKey(spec);
        lotId = lotIdByKey[key];
        if (lotId != 0) return lotId;

        lotId = ++lotCount;
        lotIdByKey[key] = lotId;
        _lots[lotId] = spec;
        emit LotCreated(lotId, key, spec);
    }

    function mint(address to, uint256 lotId, uint256 grams) external override onlyRole(MINTER_ROLE) {
        _requireLot(lotId);
        _mint(to, lotId, grams, "");
    }

    function lotKey(LotSpec memory spec) public pure returns (bytes32) {
        return keccak256(abi.encode(spec));
    }

    function lotSpec(uint256 lotId) external view returns (LotSpec memory) {
        _requireLot(lotId);
        return _lots[lotId];
    }

    function isExpired(uint256 lotId) public view returns (bool) {
        _requireLot(lotId);
        return clock.today() > _lots[lotId].expiryDay;
    }

    /// @notice Derived on read, never stored: Active -> Expired (clock passed expiry) -> Closed (no supply left).
    function lotStatus(uint256 lotId) external view returns (LotStatus) {
        if (lotId == 0 || lotId > lotCount) return LotStatus.None;
        if (clock.today() <= _lots[lotId].expiryDay) return LotStatus.Active;
        return totalSupply(lotId) == 0 ? LotStatus.Closed : LotStatus.Expired;
    }

    function supportsInterface(bytes4 interfaceId)
        public
        view
        override(ERC1155, AccessControl)
        returns (bool)
    {
        return super.supportsInterface(interfaceId);
    }

    function _update(address from, address to, uint256[] memory ids, uint256[] memory values)
        internal
        override(ERC1155, ERC1155Supply)
    {
        // Burns (to == 0) are always allowed so expired stock can be cleared.
        if (to != address(0)) {
            uint32 day = clock.today();
            for (uint256 i = 0; i < ids.length; ++i) {
                uint32 expiryDay = _lots[ids[i]].expiryDay;
                if (day > expiryDay) revert LotExpired(ids[i], expiryDay, day);
            }
        }
        super._update(from, to, ids, values);
    }

    function _requireLot(uint256 lotId) private view {
        if (lotId == 0 || lotId > lotCount) revert UnknownLot(lotId);
    }
}
