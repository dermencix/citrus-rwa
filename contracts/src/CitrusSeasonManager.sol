// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ReentrancyGuardTransient} from "@openzeppelin/contracts/utils/ReentrancyGuardTransient.sol";
import {SafeCast} from "@openzeppelin/contracts/utils/math/SafeCast.sol";
import {ISimClock} from "./interfaces/ISimClock.sol";
import {ICitrusTreeNFT} from "./interfaces/ICitrusTreeNFT.sol";
import {ICitrusHarvestToken, LotSpec} from "./interfaces/ICitrusHarvestToken.sol";

/// @title CitrusSeasonManager
/// @notice Per-crop seasons: snapshot of beneficiaries, harvest day planning, producer reports,
///         auditor approval, producer agreement split and pull-based claims of harvest lot tokens.
///
/// State machine: Open -> Snapshotting -> Locked -> Harvesting -> Finalized
contract CitrusSeasonManager is AccessControl, ReentrancyGuardTransient {
    bytes32 public constant PRODUCER_ROLE = keccak256("PRODUCER_ROLE");
    bytes32 public constant AUDITOR_ROLE = keccak256("AUDITOR_ROLE");

    uint16 public constant BPS_DENOMINATOR = 10_000;
    /// @notice Upper bound of the batch functions (ADR-0011): bounded loops, measured up to 50.
    uint256 public constant MAX_BATCH = 50;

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
        HarvestShare,
        FixedFee, // not implemented in v0.1
        Hybrid // not implemented in v0.1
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

    constructor(address admin, ISimClock clock_, ICitrusTreeNFT trees_, ICitrusHarvestToken harvestToken_) {
        if (
            admin == address(0) || address(clock_) == address(0) || address(trees_) == address(0)
                || address(harvestToken_) == address(0)
        ) revert ZeroAddress();
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        clock = clock_;
        trees = trees_;
        harvestToken = harvestToken_;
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
    ///         according to the producer agreement. No tokens are minted here.
    function approveReport(uint256 reportId) external onlyRole(AUDITOR_ROLE) {
        HarvestReport storage r = _pendingReport(reportId);
        if (msg.sender == r.submitter) revert SelfApproval(msg.sender);
        Season storage s = _seasons[r.seasonId];
        _requireState(s, SeasonState.Harvesting);

        r.status = ReportStatus.Approved;
        r.auditor = msg.sender;
        s.approved += 1;

        // A zero harvest is approved without a lot or claimable balance.
        if (r.grams == 0) {
            emit ReportApproved(reportId, msg.sender, 0, 0, 0);
            return;
        }

        TreeSeason storage ts = _treeSeasons[r.seasonId][r.treeId];
        uint256 lotId = harvestToken.getOrCreateLot(_lotSpecFor(s.config, ts.harvestDay, r.grade));
        r.lotId = lotId;

        (uint256 beneficiaryGrams, uint256 producerGrams) =
            splitHarvest(r.grams, s.config.agreement.beneficiaryShareBps);
        claimable[lotId][ts.beneficiary] += beneficiaryGrams;
        claimable[lotId][s.config.producer] += producerGrams;
        lotApprovedGrams[lotId] += r.grams;
        // The only external call above is to our own harvest token, which has no callbacks.
        // forge-lint: disable-next-line(reentrancy-events)
        emit ReportApproved(reportId, msg.sender, lotId, beneficiaryGrams, producerGrams);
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
        if (cfg.agreement.kind != AgreementKind.HarvestShare) {
            revert AgreementNotSupported(cfg.agreement.kind);
        }
        if (cfg.agreement.beneficiaryShareBps > BPS_DENOMINATOR) revert InvalidSeasonConfig();
        // The harvest-share agreement has no fixed fee; a non-zero one would be silently ignored.
        if (cfg.agreement.fixedFeeWei != 0) revert InvalidSeasonConfig();
        // A lot's last day (harvest week end + shelf life) must fit in uint32, or approvals would overflow.
        if (uint256(cfg.windowEndDay) + 6 + cfg.shelfLifeDays > type(uint32).max) {
            revert InvalidSeasonConfig();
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
