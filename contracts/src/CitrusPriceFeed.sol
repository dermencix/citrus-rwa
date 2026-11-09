// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {ISimClock} from "./interfaces/ISimClock.sol";

/// @title CitrusPriceFeed
/// @notice Mock oracle (design doc §11.4, ADR-0003). A feeder signs reference prices off-chain with
///         EIP-712; anyone may relay a signed report. A report is accepted when
///         - the signer holds FEEDER_ROLE,
///         - its day is after the last reported day for that crop and grade (no replay) and not in
///           the future (SimClock),
///         - the price is positive and within `maxDeviationBps` of the previous price.
///         ORACLE_ADMIN_ROLE can write a report without the deviation check (a real market jump);
///         such reports are flagged in the event. `sourceHash` points to the off-chain rows the
///         price was computed from.
contract CitrusPriceFeed is AccessControl, EIP712 {
    bytes32 public constant FEEDER_ROLE = keccak256("FEEDER_ROLE");
    bytes32 public constant ORACLE_ADMIN_ROLE = keccak256("ORACLE_ADMIN_ROLE");
    bytes32 public constant REPORT_TYPEHASH =
        keccak256("Report(uint16 cropId,uint8 grade,uint32 day,uint256 pricePerGram,bytes32 sourceHash)");
    uint16 public constant BPS_DENOMINATOR = 10_000;

    struct Report {
        uint16 cropId;
        uint8 grade; // 1 = A, 2 = B, 3 = C
        uint32 day; // SimClock day the price is for
        uint256 pricePerGram; // SIM-wei per gram
        bytes32 sourceHash; // hash of the off-chain data behind the price
    }

    struct Latest {
        uint256 pricePerGram;
        uint32 day;
        bytes32 sourceHash;
    }

    ISimClock public immutable clock;
    uint32 public heartbeatDays;
    uint16 public maxDeviationBps;

    mapping(uint16 cropId => mapping(uint8 grade => Latest)) private _latest;

    event PriceReported(
        uint16 indexed cropId,
        uint8 indexed grade,
        uint32 day,
        uint256 pricePerGram,
        bytes32 sourceHash,
        address signer,
        bool adminOverride
    );
    event FeedConfigUpdated(uint32 heartbeatDays, uint16 maxDeviationBps);

    error InvalidReport();
    error ZeroAddress();
    error InvalidConfig();
    error SignerNotFeeder(address signer);
    error StaleReport(uint32 day, uint32 lastDay);
    error FutureReport(uint32 day, uint32 today);
    error DeviationTooLarge(uint256 previous, uint256 price, uint16 maxDeviationBps);

    constructor(address admin, ISimClock clock_, uint32 heartbeatDays_, uint16 maxDeviationBps_)
        EIP712("CitrusPriceFeed", "1")
    {
        if (admin == address(0) || address(clock_) == address(0)) revert ZeroAddress();
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(ORACLE_ADMIN_ROLE, admin);
        clock = clock_;
        _setConfig(heartbeatDays_, maxDeviationBps_);
    }

    // ---------------------------------------------------------------------
    // Reports
    // ---------------------------------------------------------------------

    /// @notice Accepts a report signed by a feeder. Callable by anyone (relay).
    function submit(Report calldata r, bytes calldata signature) external {
        address signer = ECDSA.recover(digest(r), signature);
        if (!hasRole(FEEDER_ROLE, signer)) revert SignerNotFeeder(signer);
        Latest memory prev = _check(r);
        if (prev.pricePerGram != 0) {
            uint256 diff = r.pricePerGram > prev.pricePerGram
                ? r.pricePerGram - prev.pricePerGram
                : prev.pricePerGram - r.pricePerGram;
            if (diff * BPS_DENOMINATOR > prev.pricePerGram * maxDeviationBps) {
                revert DeviationTooLarge(prev.pricePerGram, r.pricePerGram, maxDeviationBps);
            }
        }
        _store(r, signer, false);
    }

    /// @notice Oracle admin writes a report directly, without the deviation check.
    function adminSubmit(Report calldata r) external onlyRole(ORACLE_ADMIN_ROLE) {
        _check(r);
        _store(r, msg.sender, true);
    }

    function setConfig(uint32 heartbeatDays_, uint16 maxDeviationBps_) external onlyRole(ORACLE_ADMIN_ROLE) {
        _setConfig(heartbeatDays_, maxDeviationBps_);
    }

    // ---------------------------------------------------------------------
    // Views
    // ---------------------------------------------------------------------

    /// @notice EIP-712 digest a feeder signs (`eth_signTypedData_v4` produces the same).
    function digest(Report calldata r) public view returns (bytes32) {
        return _hashTypedDataV4(
            keccak256(abi.encode(REPORT_TYPEHASH, r.cropId, r.grade, r.day, r.pricePerGram, r.sourceHash))
        );
    }

    function latest(uint16 cropId, uint8 grade)
        external
        view
        returns (uint256 pricePerGram, uint32 day, bytes32 sourceHash)
    {
        Latest memory l = _latest[cropId][grade];
        return (l.pricePerGram, l.day, l.sourceHash);
    }

    /// @notice A report exists and is at most `heartbeatDays` old.
    function isFresh(uint16 cropId, uint8 grade) public view returns (bool) {
        Latest memory l = _latest[cropId][grade];
        return l.pricePerGram != 0 && clock.today() - l.day <= heartbeatDays;
    }

    // ---------------------------------------------------------------------
    // Internal
    // ---------------------------------------------------------------------

    function _check(Report calldata r) private view returns (Latest memory prev) {
        if (r.cropId == 0 || r.grade == 0 || r.grade > 3 || r.pricePerGram == 0) revert InvalidReport();
        prev = _latest[r.cropId][r.grade];
        // Day 0 is a valid first report; afterwards days must strictly increase.
        if (prev.pricePerGram != 0 && r.day <= prev.day) revert StaleReport(r.day, prev.day);
        uint32 today = clock.today();
        if (r.day > today) revert FutureReport(r.day, today);
    }

    function _store(Report calldata r, address signer, bool adminOverride) private {
        _latest[r.cropId][r.grade] = Latest(r.pricePerGram, r.day, r.sourceHash);
        // The only external call before this is the view read of our own SimClock in _check.
        // forge-lint: disable-next-line(reentrancy-events)
        emit PriceReported(r.cropId, r.grade, r.day, r.pricePerGram, r.sourceHash, signer, adminOverride);
    }

    function _setConfig(uint32 heartbeatDays_, uint16 maxDeviationBps_) private {
        if (heartbeatDays_ == 0 || maxDeviationBps_ == 0 || maxDeviationBps_ > BPS_DENOMINATOR) {
            revert InvalidConfig();
        }
        heartbeatDays = heartbeatDays_;
        maxDeviationBps = maxDeviationBps_;
        emit FeedConfigUpdated(heartbeatDays_, maxDeviationBps_);
    }
}
