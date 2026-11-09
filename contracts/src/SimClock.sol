// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ISimClock} from "./interfaces/ISimClock.sol";

/// @title SimClock
/// @notice Simulation day counter. Business rules read this instead of block.timestamp so the
///         game clock can run at any speed and tests stay deterministic. It only moves forward.
contract SimClock is ISimClock, AccessControl {
    bytes32 public constant CLOCK_KEEPER_ROLE = keccak256("CLOCK_KEEPER_ROLE");

    uint32 public override today;

    event DayAdvanced(uint32 previousDay, uint32 newDay);

    error DayNotInFuture(uint32 today, uint32 requested);
    error ZeroAddress();

    constructor(address admin) {
        if (admin == address(0)) revert ZeroAddress();
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(CLOCK_KEEPER_ROLE, admin);
    }

    function advanceTo(uint32 day) external onlyRole(CLOCK_KEEPER_ROLE) {
        uint32 previous = today;
        if (day <= previous) revert DayNotInFuture(previous, day);
        today = day;
        emit DayAdvanced(previous, day);
    }
}
