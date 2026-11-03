// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

interface ISimClock {
    /// @notice Current simulation day index. Day 0 is the scenario start date.
    function today() external view returns (uint32);
}
