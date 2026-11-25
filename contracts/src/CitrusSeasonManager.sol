// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {ReentrancyGuardTransient} from "@openzeppelin/contracts/utils/ReentrancyGuardTransient.sol";
import {SafeCast} from "@openzeppelin/contracts/utils/math/SafeCast.sol";
import {ISimClock} from "./interfaces/ISimClock.sol";
import {ICitrusTreeNFT} from "./interfaces/ICitrusTreeNFT.sol";
import {ICitrusHarvestToken, LotSpec} from "./interfaces/ICitrusHarvestToken.sol";

/// @title CitrusSeasonManager
/// @notice Per-crop seasons: snapshot of beneficiaries, harvest day planning, producer reports,
///         auditor approval, producer agreement split and pull-based claims of harvest lot tokens.
///         Fixed-fee and hybrid agreements (M11, ADR-0013) charge a per-tree service fee in SIM, paid
///         straight to the producer while the season is Locked; an unpaid tree's share goes to the
///         producer when its report is approved.
///
/// State machine: Open -> Snapshotting -> Locked -> Harvesting -> Finalized
contract CitrusSeasonManager is AccessControl, ReentrancyGuardTransient {
    using SafeERC20 for IERC20;

    bytes32 public constant PRODUCER_ROLE = keccak256("PRODUCER_ROLE");
    bytes32 public constant AUDITOR_ROLE = keccak256("AUDITOR_ROLE");

    uint16 public constant BPS_DENOMINATOR = 10_000;
    /// @notice Upper bound of the batch functions (ADR-0011): bounded loops, measured up to 50.
    uint256 public constant MAX_BATCH = 50;
    /// @notice Upper bound of a per-tree service fee: `fee * MAX_BATCH` cannot overflow.
    uint256 public constant MAX_FEE_WEI = type(uint128).max;

    enum SeasonState {
        None,
        Open,
        Snapshotting,
        Locked,
        Harvesting,
        Finalized
    }

    enum AgreementKind {
        None,
        HarvestShare, // beneficiary share of the harvest, no fee
        FixedFee, // per-tree service fee, the whole harvest to the beneficiary
        Hybrid // per-tree service fee plus a beneficiary share below 100%
    }

    enum ReportStatus {
        None,
        Pending,
        Approved,
        Rejected
    }

    struct ProducerAgreement {
        AgreementKind kind;
        uint16 beneficiaryShareBps;
        uint256 fixedFeeWei;
    }

    struct SeasonConfig {
        uint16 cropId;
        uint16 marketingYear; // 2026 => "2026/27"
        uint32 locationId;
        address producer; // receives the producer share
        uint32 windowStartDay;
        uint32 windowEndDay;
        uint32 planDeadlineDay; // beneficiaries may pick a day until this day (inclusive)
        uint16 dailyCapacity; // trees per day
        uint32 shelfLifeDays; // added to the end of the harvest week
        uint8 storageClass;
        ProducerAgreement agreement;
    }

    struct Season {
        SeasonConfig config;
        SeasonState state;
        uint32 treeCount; // trees of the crop when the snapshot started
        uint32 snapshotted;
        uint32 planned;
        uint32 approved;
    }

    struct TreeSeason {
        address beneficiary;
        uint32 harvestDay;
        bool planned;
        uint256 latestReportId;
    }

    struct HarvestReport {
        uint256 seasonId;
        uint256 treeId;
        uint64 grams;
        uint8 grade;
        bytes32 reportHash;
        address submitter;
        address auditor;
        ReportStatus status;
        uint256 lotId;
    }

    ISimClock public immutable clock;
    ICitrusTreeNFT public immutable trees;
    ICitrusHarvestToken public immutable harvestToken;
    IERC20 public immutable sim;

    uint256 public seasonCount;
    uint256 public reportCount;

    mapping(uint256 seasonId => Season) private _seasons;
    mapping(uint16 cropId => mapping(uint16 marketingYear => uint256 seasonId)) public seasonIdOf;
    mapping(uint16 cropId => uint256 seasonId) public snapshottingSeasonOf;
    mapping(uint256 seasonId => mapping(uint256 treeId => TreeSeason)) private _treeSeasons;
    mapping(uint256 seasonId => mapping(uint32 day => uint16 trees)) public plannedOnDay;
    mapping(uint256 reportId => HarvestReport) private _reports;

    mapping(uint256 lotId => mapping(address account => uint256 grams)) public claimable;
    mapping(uint256 lotId => uint256 grams) public lotApprovedGrams;
    mapping(uint256 lotId => uint256 grams) public lotClaimedGrams;
    /// @notice Service fee of a tree-season paid (fixed-fee and hybrid seasons only).
    mapping(uint256 seasonId => mapping(uint256 treeId => bool)) public feePaid;

    event SeasonOpened(
        uint256 indexed seasonId, uint16 indexed cropId, uint16 marketingYear, SeasonConfig config
    );
    event SeasonStateChanged(uint256 indexed seasonId, SeasonState state);
    event SeasonConfigUpdated(uint256 indexed seasonId, SeasonConfig config);
    event BeneficiaryRecorded(uint256 indexed seasonId, uint256 indexed treeId, address indexed beneficiary);
    event HarvestDayChosen(uint256 indexed seasonId, uint256 indexed treeId, uint32 day);
    event HarvestDaySetByProducer(
        uint256 indexed seasonId, uint256 indexed treeId, uint32 previousDay, uint32 day
    );
    event ReportSubmitted(
        uint256 indexed reportId,
        uint256 indexed seasonId,
        uint256 indexed treeId,
        uint64 grams,
        uint8 grade,
        bytes32 reportHash,
        address submitter
    );
    event ReportApproved(
        uint256 indexed reportId,
        address indexed auditor,
        uint256 lotId,
        uint256 beneficiaryGrams,
        uint256 producerGrams
    );
    event ReportRejected(uint256 indexed reportId, address indexed auditor, bytes32 reasonHash);
    event Claimed(uint256 indexed lotId, address indexed account, address indexed recipient, uint256 grams);
    event ServiceFeePaid(
        uint256 indexed seasonId,
        uint256 indexed treeId,
        address indexed payer,
        address producer,
        uint256 amount
    );
    /// @notice The beneficiary's share of an approved report went to the producer because the tree's
    ///         service fee was not paid; `grams` is the share the beneficiary would have received.
    event ShareForfeited(
        uint256 indexed reportId,
        uint256 indexed seasonId,
        uint256 indexed treeId,
        address beneficiary,
        uint256 grams
    );

    error InvalidSeasonConfig();
    error InsufficientCapacity(uint256 capacity, uint32 treeCount);
    error SeasonKeyChanged();
    error AgreementNotSupported(AgreementKind kind);
    error SeasonAlreadyExists(uint16 cropId, uint16 marketingYear);
    error UnknownSeason(uint256 seasonId);
    error WrongSeasonState(SeasonState expected, SeasonState actual);
    error SnapshotInProgress(uint16 cropId, uint256 seasonId);
    error NoTreesForCrop(uint16 cropId);
    error TreeNotInCrop(uint256 treeId, uint16 cropId);
    error AlreadySnapshotted(uint256 treeId);
    error SnapshotIncomplete(uint32 snapshotted, uint32 treeCount);
    error NotBeneficiary(address caller, address beneficiary);
    error TreeNotInSeason(uint256 treeId);
    error PlanDeadlinePassed(uint32 deadline, uint32 today);
    error PlanDeadlineNotPassed(uint32 deadline, uint32 today);
    error DayOutsideWindow(uint32 day, uint32 windowStart, uint32 windowEnd);
    error DayAtCapacity(uint32 day, uint16 capacity);
    error DayInPast(uint32 day, uint32 today);
    error HarvestNotPlanned(uint256 treeId);
    error UnplannedTrees(uint32 planned, uint32 treeCount);
    error HarvestDayNotReached(uint32 harvestDay, uint32 today);
    error ReportAlreadyOpen(uint256 reportId, ReportStatus status);
    error InvalidGrade();
    error UnknownReport(uint256 reportId);
    error ReportNotPending(uint256 reportId, ReportStatus status);
    error SelfApproval(address account);
    error ReportsOutstanding(uint32 approved, uint32 treeCount);
    error NothingToClaim(uint256 lotId, address account);
    error ZeroRecipient();
    error ZeroAddress();
    error NotSeasonProducer(address caller, address producer);
    error EmptyBatch();
    error BatchTooLarge(uint256 length, uint256 max);
    error LengthMismatch(uint256 ids, uint256 values);
    error IdsNotAscending(uint256 index);
    error FeeNotDue(uint256 seasonId, uint256 treeId);
    error FeeAlreadyPaid(uint256 treeId);
    error FeeDeadlinePassed(uint32 deadline, uint32 today);

    constructor(
        address admin,
        ISimClock clock_,
        ICitrusTreeNFT trees_,
        ICitrusHarvestToken harvestToken_,
        IERC20 sim_
    ) {
        if (
            admin == address(0) || address(clock_) == address(0) || address(trees_) == address(0)
                || address(harvestToken_) == address(0) || address(sim_) == address(0)
        ) revert ZeroAddress();
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        clock = clock_;
        trees = trees_;
        harvestToken = harvestToken_;
        sim = sim_;
    }

    // ---------------------------------------------------------------------
    // Season lifecycle (admin)
    // ---------------------------------------------------------------------

    /// @notice Opens a season. The window must have room for every tree of the crop known now;
    ///         `beginSnapshot` checks again once the tree count is fixed.
    function openSeason(SeasonConfig calldata cfg)
        external
        onlyRole(DEFAULT_ADMIN_ROLE)
        returns (uint256 seasonId)
    {
        _validateConfig(cfg);
        _requireCapacity(cfg, trees.treeCountByCrop(cfg.cropId));
        if (seasonIdOf[cfg.cropId][cfg.marketingYear] != 0) {
            revert SeasonAlreadyExists(cfg.cropId, cfg.marketingYear);
        }

        seasonId = ++seasonCount;
        Season storage s = _seasons[seasonId];
        s.config = cfg;
        s.state = SeasonState.Open;
        seasonIdOf[cfg.cropId][cfg.marketingYear] = seasonId;

        emit SeasonOpened(seasonId, cfg.cropId, cfg.marketingYear, cfg);
        emit SeasonStateChanged(seasonId, SeasonState.Open);
    }

    /// @notice Changes an `Open` season's window, deadline, capacity, terms or agreement. Crop and
    ///         marketing year stay; once the snapshot starts the configuration is final.
    function updateSeasonConfig(uint256 seasonId, SeasonConfig calldata cfg)
        external
        onlyRole(DEFAULT_ADMIN_ROLE)
    {
        Season storage s = _season(seasonId);
        _requireState(s, SeasonState.Open);
        if (cfg.cropId != s.config.cropId || cfg.marketingYear != s.config.marketingYear) {
            revert SeasonKeyChanged();
        }
        _validateConfig(cfg);
        _requireCapacity(cfg, trees.treeCountByCrop(cfg.cropId));
        s.config = cfg;
        emit SeasonConfigUpdated(seasonId, cfg);
    }

    /// @notice Freezes transfers of the season's crop and fixes the number of trees to snapshot.
    function beginSnapshot(uint256 seasonId) external onlyRole(DEFAULT_ADMIN_ROLE) {
        Season storage s = _season(seasonId);
        _requireState(s, SeasonState.Open);
        uint16 cropId = s.config.cropId;

        uint256 other = snapshottingSeasonOf[cropId];
        if (other != 0) revert SnapshotInProgress(cropId, other);
        uint32 count = trees.treeCountByCrop(cropId);
        if (count == 0) revert NoTreesForCrop(cropId);
        // Trees may have been minted since the season opened: every one needs a harvest day.
        _requireCapacity(s.config, count);

        s.treeCount = count;
        snapshottingSeasonOf[cropId] = seasonId;
        _setState(seasonId, s, SeasonState.Snapshotting);
        trees.setCropFrozen(cropId, true);
    }

    /// @notice Records current owners as beneficiaries. Permissionless: owners cannot change while frozen.
    function snapshotBatch(uint256 seasonId, uint256[] calldata treeIds) external {
        Season storage s = _season(seasonId);
        _requireState(s, SeasonState.Snapshotting);
        uint16 cropId = s.config.cropId;

        // Batch size is chosen by the caller, so calls in the loop cannot be used to block anyone.
        for (uint256 i = 0; i < treeIds.length; ++i) {
            uint256 treeId = treeIds[i];
            // forge-lint: disable-next-line(calls-loop)
            if (trees.cropOf(treeId) != cropId) revert TreeNotInCrop(treeId, cropId);
            TreeSeason storage ts = _treeSeasons[seasonId][treeId];
            if (ts.beneficiary != address(0)) revert AlreadySnapshotted(treeId);

            // forge-lint: disable-next-line(calls-loop)
            address owner = trees.ownerOf(treeId);
            ts.beneficiary = owner;
            emit BeneficiaryRecorded(seasonId, treeId, owner);
        }
        s.snapshotted += SafeCast.toUint32(treeIds.length);
    }

    /// @notice Completes the snapshot once every tree is recorded and reopens transfers.
    function finalizeSnapshot(uint256 seasonId) external onlyRole(DEFAULT_ADMIN_ROLE) {
        Season storage s = _season(seasonId);
        _requireState(s, SeasonState.Snapshotting);
        if (s.snapshotted != s.treeCount) revert SnapshotIncomplete(s.snapshotted, s.treeCount);

        uint16 cropId = s.config.cropId;
        delete snapshottingSeasonOf[cropId];
        _setState(seasonId, s, SeasonState.Locked);
        trees.setCropFrozen(cropId, false);
    }

    /// @notice Starts harvesting after the plan deadline once every tree has a harvest day.
    function startHarvest(uint256 seasonId) external onlyRole(DEFAULT_ADMIN_ROLE) {
        Season storage s = _season(seasonId);
        _requireState(s, SeasonState.Locked);
        uint32 today = clock.today();
        if (today <= s.config.planDeadlineDay) revert PlanDeadlineNotPassed(s.config.planDeadlineDay, today);
        if (s.planned != s.treeCount) revert UnplannedTrees(s.planned, s.treeCount);
        _setState(seasonId, s, SeasonState.Harvesting);
    }

    function finalizeSeason(uint256 seasonId) external onlyRole(DEFAULT_ADMIN_ROLE) {
        Season storage s = _season(seasonId);
        _requireState(s, SeasonState.Harvesting);
        if (s.approved != s.treeCount) revert ReportsOutstanding(s.approved, s.treeCount);
        _setState(seasonId, s, SeasonState.Finalized);
    }

    // ---------------------------------------------------------------------
    // Harvest planning
    // ---------------------------------------------------------------------

    /// @notice The season beneficiary picks (or changes) a harvest day until the plan deadline.
    function chooseHarvestDay(uint256 seasonId, uint256 treeId, uint32 day) external {
        Season storage s = _season(seasonId);
        _requireState(s, SeasonState.Locked);
        TreeSeason storage ts = _treeSeasons[seasonId][treeId];
        if (ts.beneficiary == address(0)) revert TreeNotInSeason(treeId);
        if (msg.sender != ts.beneficiary) revert NotBeneficiary(msg.sender, ts.beneficiary);
        uint32 today = clock.today();
        if (today > s.config.planDeadlineDay) revert PlanDeadlinePassed(s.config.planDeadlineDay, today);

        _plan(seasonId, s, ts, day);
        emit HarvestDayChosen(seasonId, treeId, day);
    }

    /// @notice Several of the caller's trees in one transaction, all or nothing (ADR-0011). Capacity
    ///         is checked against the final plan, so trees can swap days that are full one by one.
    /// @param treeIds Strictly ascending (no duplicates), at most MAX_BATCH; `harvestDays` in the same order.
    function chooseHarvestDays(uint256 seasonId, uint256[] calldata treeIds, uint32[] calldata harvestDays)
        external
    {
        Season storage s = _season(seasonId);
        _requireState(s, SeasonState.Locked);
        uint32 today = clock.today();
        if (today > s.config.planDeadlineDay) revert PlanDeadlinePassed(s.config.planDeadlineDay, today);
        _requireBatch(treeIds, harvestDays.length);
        for (uint256 i = 0; i < treeIds.length; ++i) {
            TreeSeason storage ts = _treeSeasons[seasonId][treeIds[i]];
            if (ts.beneficiary == address(0)) revert TreeNotInSeason(treeIds[i]);
            if (msg.sender != ts.beneficiary) revert NotBeneficiary(msg.sender, ts.beneficiary);
        }
        _planBatch(seasonId, s, treeIds, harvestDays);
        for (uint256 i = 0; i < treeIds.length; ++i) {
            emit HarvestDayChosen(seasonId, treeIds[i], harvestDays[i]);
        }
    }

    /// @notice After the plan deadline the producer assigns default days to unplanned trees and
    ///         records forced reschedules (weather, disease) for trees without an open report.
    function producerSetHarvestDay(uint256 seasonId, uint256 treeId, uint32 day)
        external
        onlyRole(PRODUCER_ROLE)
    {
        Season storage s = _season(seasonId);
        if (s.state != SeasonState.Locked && s.state != SeasonState.Harvesting) {
            revert WrongSeasonState(SeasonState.Locked, s.state);
        }
        _requireSeasonProducer(s);
        uint32 today = clock.today();
        if (today <= s.config.planDeadlineDay) revert PlanDeadlineNotPassed(s.config.planDeadlineDay, today);
        // A plan is about the future: a day before today would date the lot week and expiry back.
        // A harvest that already happened is reported late on its planned day instead.
        if (day < today) revert DayInPast(day, today);
        TreeSeason storage ts = _treeSeasons[seasonId][treeId];
        if (ts.beneficiary == address(0)) revert TreeNotInSeason(treeId);
        _requireNoOpenReport(ts);

        uint32 previous = ts.harvestDay;
        _plan(seasonId, s, ts, day);
        emit HarvestDaySetByProducer(seasonId, treeId, previous, day);
    }

    /// @notice `producerSetHarvestDay` for several trees, all or nothing, capacity checked against the
    ///         final plan (ADR-0011). Same rules per tree: today or later, no open report.
    function producerSetHarvestDays(
        uint256 seasonId,
        uint256[] calldata treeIds,
        uint32[] calldata harvestDays
    ) external onlyRole(PRODUCER_ROLE) {
        Season storage s = _season(seasonId);
        if (s.state != SeasonState.Locked && s.state != SeasonState.Harvesting) {
            revert WrongSeasonState(SeasonState.Locked, s.state);
        }
        _requireSeasonProducer(s);
        uint32 today = clock.today();
        if (today <= s.config.planDeadlineDay) revert PlanDeadlineNotPassed(s.config.planDeadlineDay, today);
        _requireBatch(treeIds, harvestDays.length);
        for (uint256 i = 0; i < treeIds.length; ++i) {
            if (harvestDays[i] < today) revert DayInPast(harvestDays[i], today);
            TreeSeason storage ts = _treeSeasons[seasonId][treeIds[i]];
            if (ts.beneficiary == address(0)) revert TreeNotInSeason(treeIds[i]);
            _requireNoOpenReport(ts);
        }
        uint32[] memory previous = _planBatch(seasonId, s, treeIds, harvestDays);
        for (uint256 i = 0; i < treeIds.length; ++i) {
            emit HarvestDaySetByProducer(seasonId, treeIds[i], previous[i], harvestDays[i]);
        }
    }

    // ---------------------------------------------------------------------
    // Service fees (fixed-fee and hybrid agreements, ADR-0013)
    // ---------------------------------------------------------------------

    /// @notice Pays the service fee of several trees straight to the season's producer, all or nothing.
    ///         Anyone may pay (usually the beneficiary). Only while the season is Locked, until the plan
    ///         deadline (inclusive): the fee is paid before the harvest is known. Not due for the
    ///         producer's own trees. An unpaid tree's beneficiary share goes to the producer on approval.
    /// @param treeIds Strictly ascending (no duplicates), at most MAX_BATCH. There is no single-tree
    ///        variant: one tree is a batch of one.
    function payServiceFees(uint256 seasonId, uint256[] calldata treeIds) external nonReentrant {
        Season storage s = _season(seasonId);
        _requireState(s, SeasonState.Locked);
        uint32 today = clock.today();
        if (today > s.config.planDeadlineDay) revert FeeDeadlinePassed(s.config.planDeadlineDay, today);
        _requireBatch(treeIds, treeIds.length);

        address producer = s.config.producer;
        uint256 fee = s.config.agreement.fixedFeeWei;
        bool charges = _chargesFee(s.config.agreement.kind);
        for (uint256 i = 0; i < treeIds.length; ++i) {
            uint256 treeId = treeIds[i];
            address beneficiary = _treeSeasons[seasonId][treeId].beneficiary;
            if (beneficiary == address(0)) revert TreeNotInSeason(treeId);
            if (!charges || beneficiary == producer) revert FeeNotDue(seasonId, treeId);
            if (feePaid[seasonId][treeId]) revert FeeAlreadyPaid(treeId);
            feePaid[seasonId][treeId] = true;
            emit ServiceFeePaid(seasonId, treeId, msg.sender, producer, fee);
        }
        // fee <= MAX_FEE_WEI and length <= MAX_BATCH: no overflow.
        sim.safeTransferFrom(msg.sender, producer, fee * treeIds.length);
    }

    // ---------------------------------------------------------------------
    // Reports and approval
    // ---------------------------------------------------------------------

    function submitReport(uint256 seasonId, uint256 treeId, uint64 grams, uint8 grade, bytes32 reportHash)
        external
        onlyRole(PRODUCER_ROLE)
        returns (uint256 reportId)
    {
        Season storage s = _season(seasonId);
        _requireState(s, SeasonState.Harvesting);
        _requireSeasonProducer(s);
        TreeSeason storage ts = _treeSeasons[seasonId][treeId];
        if (ts.beneficiary == address(0)) revert TreeNotInSeason(treeId);
        if (!ts.planned) revert HarvestNotPlanned(treeId);
        uint32 today = clock.today();
        if (today < ts.harvestDay) revert HarvestDayNotReached(ts.harvestDay, today);
        if (grade == 0) revert InvalidGrade();
        _requireNoOpenReport(ts);

        reportId = ++reportCount;
        _reports[reportId] = HarvestReport({
            seasonId: seasonId,
            treeId: treeId,
            grams: grams,
            grade: grade,
            reportHash: reportHash,
            submitter: msg.sender,
            auditor: address(0),
            status: ReportStatus.Pending,
            lotId: 0
        });
        ts.latestReportId = reportId;
        emit ReportSubmitted(reportId, seasonId, treeId, grams, grade, reportHash, msg.sender);
    }

    /// @notice Approves a report, assigns it to its standard lot and credits claimable grams
    ///         according to the producer agreement. No tokens are minted here. In a fixed-fee or hybrid
    ///         season a tree whose fee is still due (`feeDue > 0`) forfeits its beneficiary share to the
    ///         producer (`ShareForfeited`, emitted after `ReportApproved`, also for a zero harvest).
    function approveReport(uint256 reportId) external onlyRole(AUDITOR_ROLE) {
        HarvestReport storage r = _pendingReport(reportId);
        if (msg.sender == r.submitter) revert SelfApproval(msg.sender);
        uint256 seasonId = r.seasonId;
        Season storage s = _seasons[seasonId];
        _requireState(s, SeasonState.Harvesting);

        r.status = ReportStatus.Approved;
        r.auditor = msg.sender;
        s.approved += 1;

        uint256 treeId = r.treeId;
        TreeSeason storage ts = _treeSeasons[seasonId][treeId];
        address beneficiary = ts.beneficiary;
        bool forfeit = _feeDue(s, seasonId, treeId, beneficiary) > 0;

        // A zero harvest is approved without a lot or claimable balance.
        if (r.grams == 0) {
            emit ReportApproved(reportId, msg.sender, 0, 0, 0);
            if (forfeit) emit ShareForfeited(reportId, seasonId, treeId, beneficiary, 0);
            return;
        }

        uint256 lotId = harvestToken.getOrCreateLot(_lotSpecFor(s.config, ts.harvestDay, r.grade));
        r.lotId = lotId;

        (uint256 beneficiaryGrams, uint256 producerGrams) =
            splitHarvest(r.grams, s.config.agreement.beneficiaryShareBps);
        uint256 forfeited = forfeit ? beneficiaryGrams : 0;
        if (forfeit) {
            beneficiaryGrams = 0;
            producerGrams = r.grams;
        }
        claimable[lotId][beneficiary] += beneficiaryGrams;
        claimable[lotId][s.config.producer] += producerGrams;
        lotApprovedGrams[lotId] += r.grams;
        // The only external call above is to our own harvest token, which has no callbacks.
        // forge-lint: disable-next-line(reentrancy-events)
        emit ReportApproved(reportId, msg.sender, lotId, beneficiaryGrams, producerGrams);
        // forge-lint: disable-next-line(reentrancy-events)
        if (forfeit) emit ShareForfeited(reportId, seasonId, treeId, beneficiary, forfeited);
    }

    function rejectReport(uint256 reportId, bytes32 reasonHash) external onlyRole(AUDITOR_ROLE) {
        HarvestReport storage r = _pendingReport(reportId);
        if (msg.sender == r.submitter) revert SelfApproval(msg.sender);
        r.status = ReportStatus.Rejected;
        r.auditor = msg.sender;
        emit ReportRejected(reportId, msg.sender, reasonHash);
    }

    // ---------------------------------------------------------------------
    // Claims
    // ---------------------------------------------------------------------

    /// @notice Mints the caller's claimable grams of `lotId` to `recipient`. If the recipient
    ///         rejects ERC-1155 tokens the whole call reverts and the balance stays claimable.
    function claim(uint256 lotId, address recipient) external nonReentrant {
        if (recipient == address(0)) revert ZeroRecipient();
        uint256 grams = claimable[lotId][msg.sender];
        if (grams == 0) revert NothingToClaim(lotId, msg.sender);

        claimable[lotId][msg.sender] = 0;
        lotClaimedGrams[lotId] += grams;
        emit Claimed(lotId, msg.sender, recipient, grams);
        harvestToken.mint(recipient, lotId, grams);
    }

    /// @notice Claims the caller's share of several lots to `recipient` in one transaction (ADR-0011).
    ///         Every balance is settled before the first mint; any lot without a share, an expired lot
    ///         or a recipient that rejects ERC-1155 reverts the whole batch.
    /// @param lotIds Strictly ascending (no duplicates), at most MAX_BATCH.
    function claimBatch(uint256[] calldata lotIds, address recipient) external nonReentrant {
        if (recipient == address(0)) revert ZeroRecipient();
        _requireBatch(lotIds, lotIds.length);
        uint256[] memory grams = new uint256[](lotIds.length);
        for (uint256 i = 0; i < lotIds.length; ++i) {
            uint256 lotId = lotIds[i];
            uint256 amount = claimable[lotId][msg.sender];
            if (amount == 0) revert NothingToClaim(lotId, msg.sender);
            claimable[lotId][msg.sender] = 0;
            lotClaimedGrams[lotId] += amount;
            grams[i] = amount;
            emit Claimed(lotId, msg.sender, recipient, amount);
        }
        for (uint256 i = 0; i < lotIds.length; ++i) {
            // Bounded by MAX_BATCH; the minter is our own token contract.
            // forge-lint: disable-next-line(calls-loop)
            harvestToken.mint(recipient, lotIds[i], grams[i]);
        }
    }

    // ---------------------------------------------------------------------
    // Views
    // ---------------------------------------------------------------------

    /// @notice Beneficiary share is rounded down; the producer receives the remainder so the
    ///         two parts always add up to `grams`.
    function splitHarvest(uint256 grams, uint16 beneficiaryShareBps)
        public
        pure
        returns (uint256 beneficiaryGrams, uint256 producerGrams)
    {
        beneficiaryGrams = grams * beneficiaryShareBps / BPS_DENOMINATOR;
        producerGrams = grams - beneficiaryGrams;
    }

    /// @notice The service fee still owed for a tree-season: the season's `fixedFeeWei` in a fixed-fee or
    ///         hybrid season for a snapshotted tree not owned by the producer and not yet paid, else 0.
    ///         Independent of the clock: after the plan deadline an unpaid fee stays due but can no
    ///         longer be paid, and the tree's share is forfeited on approval exactly when this is > 0.
    function feeDue(uint256 seasonId, uint256 treeId) external view returns (uint256) {
        return _feeDue(_seasons[seasonId], seasonId, treeId, _treeSeasons[seasonId][treeId].beneficiary);
    }

    function getSeason(uint256 seasonId) external view returns (Season memory) {
        return _season(seasonId);
    }

    function getTreeSeason(uint256 seasonId, uint256 treeId) external view returns (TreeSeason memory) {
        return _treeSeasons[seasonId][treeId];
    }

    function getReport(uint256 reportId) external view returns (HarvestReport memory) {
        if (reportId == 0 || reportId > reportCount) revert UnknownReport(reportId);
        return _reports[reportId];
    }

    // ---------------------------------------------------------------------
    // Internal
    // ---------------------------------------------------------------------

    function _plan(uint256 seasonId, Season storage s, TreeSeason storage ts, uint32 day) private {
        SeasonConfig storage cfg = s.config;
        if (day < cfg.windowStartDay || day > cfg.windowEndDay) {
            revert DayOutsideWindow(day, cfg.windowStartDay, cfg.windowEndDay);
        }
        if (ts.planned) {
            if (ts.harvestDay == day) return;
            plannedOnDay[seasonId][ts.harvestDay] -= 1;
        } else {
            ts.planned = true;
            s.planned += 1;
        }
        if (plannedOnDay[seasonId][day] >= cfg.dailyCapacity) revert DayAtCapacity(day, cfg.dailyCapacity);
        plannedOnDay[seasonId][day] += 1;
        ts.harvestDay = day;
    }

    function _chargesFee(AgreementKind kind) private pure returns (bool) {
        return kind == AgreementKind.FixedFee || kind == AgreementKind.Hybrid;
    }

    /// @dev Unknown seasons have kind None and trees outside a season no beneficiary: both give 0.
    function _feeDue(Season storage s, uint256 seasonId, uint256 treeId, address beneficiary)
        private
        view
        returns (uint256)
    {
        if (!_chargesFee(s.config.agreement.kind)) return 0;
        if (beneficiary == address(0) || beneficiary == s.config.producer) return 0;
        if (feePaid[seasonId][treeId]) return 0;
        return s.config.agreement.fixedFeeWei;
    }

    function _lotSpecFor(SeasonConfig storage cfg, uint32 harvestDay, uint8 grade)
        private
        view
        returns (LotSpec memory)
    {
        // Expiry is anchored to the end of the harvest week so every tree harvested in the same
        // week lands in the same (fungible) lot.
        uint32 harvestWeek = harvestDay / 7;
        // Rounding down to the week start is the point here.
        // forge-lint: disable-next-line(divide-before-multiply)
        uint32 weekEndDay = harvestWeek * 7 + 6;
        return LotSpec({
            cropId: cfg.cropId,
            grade: grade,
            locationId: cfg.locationId,
            harvestWeek: harvestWeek,
            storageClass: cfg.storageClass,
            expiryDay: weekEndDay + cfg.shelfLifeDays
        });
    }

    function _requireNoOpenReport(TreeSeason storage ts) private view {
        uint256 latest = ts.latestReportId;
        if (latest == 0) return;
        ReportStatus status = _reports[latest].status;
        if (status == ReportStatus.Pending || status == ReportStatus.Approved) {
            revert ReportAlreadyOpen(latest, status);
        }
    }

    function _pendingReport(uint256 reportId) private view returns (HarvestReport storage r) {
        if (reportId == 0 || reportId > reportCount) revert UnknownReport(reportId);
        r = _reports[reportId];
        if (r.status != ReportStatus.Pending) revert ReportNotPending(reportId, r.status);
    }

    function _season(uint256 seasonId) private view returns (Season storage s) {
        s = _seasons[seasonId];
        if (s.state == SeasonState.None) revert UnknownSeason(seasonId);
    }

    function _requireState(Season storage s, SeasonState expected) private view {
        if (s.state != expected) revert WrongSeasonState(expected, s.state);
    }

    function _setState(uint256 seasonId, Season storage s, SeasonState state) private {
        s.state = state;
        emit SeasonStateChanged(seasonId, state);
    }

    function _validateConfig(SeasonConfig calldata cfg) private pure {
        if (
            cfg.cropId == 0 || cfg.producer == address(0) || cfg.dailyCapacity == 0
                || cfg.windowStartDay > cfg.windowEndDay || cfg.planDeadlineDay >= cfg.windowStartDay
        ) revert InvalidSeasonConfig();
        _validateAgreement(cfg.agreement);
        // A lot's last day (harvest week end + shelf life) must fit in uint32, or approvals would overflow.
        if (uint256(cfg.windowEndDay) + 6 + cfg.shelfLifeDays > type(uint32).max) {
            revert InvalidSeasonConfig();
        }
    }

    /// @dev Per kind (ADR-0013): harvest share has no fee (a non-zero one would be silently ignored);
    ///      fixed fee gives the whole harvest to the beneficiary; hybrid splits it strictly. A fee is
    ///      positive and at most MAX_FEE_WEI.
    function _validateAgreement(ProducerAgreement calldata a) private pure {
        AgreementKind kind = a.kind;
        uint16 bps = a.beneficiaryShareBps;
        uint256 fee = a.fixedFeeWei;
        if (kind == AgreementKind.HarvestShare) {
            if (bps > BPS_DENOMINATOR || fee != 0) revert InvalidSeasonConfig();
        } else if (kind == AgreementKind.FixedFee) {
            if (bps != BPS_DENOMINATOR || fee == 0 || fee > MAX_FEE_WEI) revert InvalidSeasonConfig();
        } else if (kind == AgreementKind.Hybrid) {
            if (bps == 0 || bps >= BPS_DENOMINATOR || fee == 0 || fee > MAX_FEE_WEI) {
                revert InvalidSeasonConfig();
            }
        } else {
            revert AgreementNotSupported(kind);
        }
    }

    /// @dev Batch shape: 1..MAX_BATCH ids, strictly ascending (so no duplicate), one value per id.
    function _requireBatch(uint256[] calldata ids, uint256 values) private pure {
        uint256 n = ids.length;
        if (n == 0) revert EmptyBatch();
        if (n > MAX_BATCH) revert BatchTooLarge(n, MAX_BATCH);
        if (values != n) revert LengthMismatch(n, values);
        for (uint256 i = 1; i < n; ++i) {
            if (ids[i] <= ids[i - 1]) revert IdsNotAscending(i);
        }
    }

    /// @dev Moves trees as one step: first every chosen tree leaves its current day, then each is
    ///      placed and the capacity checked, so the final plan is what counts. Returns the previous days.
    function _planBatch(
        uint256 seasonId,
        Season storage s,
        uint256[] calldata treeIds,
        uint32[] calldata harvestDays
    ) private returns (uint32[] memory previous) {
        SeasonConfig storage cfg = s.config;
        uint256 n = treeIds.length;
        previous = new uint32[](n);
        for (uint256 i = 0; i < n; ++i) {
            TreeSeason storage ts = _treeSeasons[seasonId][treeIds[i]];
            previous[i] = ts.harvestDay;
            if (ts.planned) {
                plannedOnDay[seasonId][ts.harvestDay] -= 1;
            } else {
                ts.planned = true;
                s.planned += 1;
            }
        }
        for (uint256 i = 0; i < n; ++i) {
            uint32 day = harvestDays[i];
            if (day < cfg.windowStartDay || day > cfg.windowEndDay) {
                revert DayOutsideWindow(day, cfg.windowStartDay, cfg.windowEndDay);
            }
            if (plannedOnDay[seasonId][day] >= cfg.dailyCapacity) {
                revert DayAtCapacity(day, cfg.dailyCapacity);
            }
            plannedOnDay[seasonId][day] += 1;
            _treeSeasons[seasonId][treeIds[i]].harvestDay = day;
        }
    }

    /// @dev The producer role works only in the producer's own seasons (several producers, v0.7+).
    function _requireSeasonProducer(Season storage s) private view {
        address producer = s.config.producer;
        if (msg.sender != producer) revert NotSeasonProducer(msg.sender, producer);
    }

    /// @dev Every tree needs a harvest day: window days x daily capacity >= trees (no overflow in uint256).
    function _requireCapacity(SeasonConfig memory cfg, uint32 treeCount) private pure {
        uint256 capacity = (uint256(cfg.windowEndDay) - cfg.windowStartDay + 1) * cfg.dailyCapacity;
        if (capacity < treeCount) revert InsufficientCapacity(capacity, treeCount);
    }
}
