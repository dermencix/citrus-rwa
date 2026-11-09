// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";

/// @title MockSIM
/// @notice Simulation-only payment token with no real value. New SIM only comes from explicit,
///         reasoned mints so money supply can be reported from events.
contract MockSIM is ERC20, AccessControl {
    bytes32 public constant MINTER_ROLE = keccak256("MINTER_ROLE");

    event SimMinted(address indexed to, uint256 amount, string reason);

    error ZeroAddress();

    constructor(address admin) ERC20("Citrus Simulation Money", "SIM") {
        if (admin == address(0)) revert ZeroAddress();
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(MINTER_ROLE, admin);
    }

    function mint(address to, uint256 amount, string calldata reason) external onlyRole(MINTER_ROLE) {
        _mint(to, amount);
        emit SimMinted(to, amount, reason);
    }
}
