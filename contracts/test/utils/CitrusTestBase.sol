// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {SimClock} from "../../src/SimClock.sol";
import {MockSIM} from "../../src/MockSIM.sol";
import {CitrusTreeNFT} from "../../src/CitrusTreeNFT.sol";
import {CitrusHarvestToken} from "../../src/CitrusHarvestToken.sol";
import {CitrusSeasonManager} from "../../src/CitrusSeasonManager.sol";
import {CitrusMarketplace} from "../../src/CitrusMarketplace.sol";

/// @notice Deploys and wires the full system with named actors and helpers to move a season forward.
abstract contract CitrusTestBase is Test {
    uint16 internal constant WASHINGTON = 1;
    uint16 internal constant VALENCIA = 2;
    uint16 internal constant YEAR = 2026;
    uint32 internal constant LOCATION_KUMLUCA = 7;
    uint8 internal constant GRADE_A = 1;
    uint8 internal constant COLD_STORAGE = 1;
    uint16 internal constant FEE_BPS = 100; // 1%

    // Season days (day 0 = 1 Sep 2026)
    uint32 internal constant PLAN_DEADLINE = 80;
    uint32 internal constant WINDOW_START = 90;
    uint32 internal constant WINDOW_END = 120;
    uint16 internal constant DAILY_CAPACITY = 2;
    uint32 internal constant SHELF_LIFE = 30;

    uint256 internal constant SIM = 1e18;
    uint256 internal constant FEE = 100 * SIM; // per-tree service fee of the fee-season helpers

    // Role ids as constants: reading them via external getters right after vm.prank would consume the prank.
    bytes32 internal constant MINTER_ROLE = keccak256("MINTER_ROLE");
    bytes32 internal constant CLOCK_KEEPER_ROLE = keccak256("CLOCK_KEEPER_ROLE");
    bytes32 internal constant SEASON_MANAGER_ROLE = keccak256("SEASON_MANAGER_ROLE");
    bytes32 internal constant LOT_MANAGER_ROLE = keccak256("LOT_MANAGER_ROLE");
    bytes32 internal constant PRODUCER_ROLE = keccak256("PRODUCER_ROLE");
    bytes32 internal constant AUDITOR_ROLE = keccak256("AUDITOR_ROLE");
    bytes32 internal constant DEFAULT_ADMIN_ROLE = 0x00;

    address internal admin = makeAddr("admin");
    address internal producer = makeAddr("producer");
    address internal auditor = makeAddr("auditor");
    address internal treasury = makeAddr("treasury");
    address internal ayse = makeAddr("ayse");
    address internal mehmet = makeAddr("mehmet");
    address internal buyer = makeAddr("buyer");

    SimClock internal clock;
    MockSIM internal sim;
    CitrusTreeNFT internal trees;
    CitrusHarvestToken internal harvest;
    CitrusSeasonManager internal seasons;
    CitrusMarketplace internal market;

    function setUp() public virtual {
        vm.startPrank(admin);
        clock = new SimClock(admin);
        sim = new MockSIM(admin);
        trees = new CitrusTreeNFT(admin, "http://localhost:8000/metadata/v1/trees/");
        harvest = new CitrusHarvestToken(admin, clock, "http://localhost:8000/metadata/v1/lots/{id}.json");
        seasons = new CitrusSeasonManager(admin, clock, trees, harvest, sim);
        market = new CitrusMarketplace(admin, clock, sim, trees, harvest, treasury, FEE_BPS);

        trees.grantRole(SEASON_MANAGER_ROLE, address(seasons));
        harvest.grantRole(LOT_MANAGER_ROLE, address(seasons));
        harvest.grantRole(MINTER_ROLE, address(seasons));
        seasons.grantRole(PRODUCER_ROLE, producer);
        seasons.grantRole(AUDITOR_ROLE, auditor);

        sim.mint(ayse, 10_000 * SIM, "genesis");
        sim.mint(mehmet, 10_000 * SIM, "genesis");
        sim.mint(buyer, 10_000 * SIM, "genesis");
        vm.stopPrank();

        vm.label(address(clock), "SimClock");
        vm.label(address(sim), "SIM");
        vm.label(address(trees), "TreeNFT");
        vm.label(address(harvest), "HarvestToken");
        vm.label(address(seasons), "SeasonManager");
        vm.label(address(market), "Marketplace");
    }

    // ---------------------------------------------------------------------
    // Helpers
    // ---------------------------------------------------------------------

    function _expectUnauthorized(address account, bytes32 role) internal {
        vm.expectRevert(
            abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, account, role)
        );
    }

    function _mintTree(address to, uint256 treeId, uint16 cropId) internal {
        vm.prank(admin);
        trees.mint(to, treeId, cropId);
    }

    function _seasonConfig(uint16 cropId)
        internal
        view
        returns (CitrusSeasonManager.SeasonConfig memory cfg)
    {
        cfg = CitrusSeasonManager.SeasonConfig({
            cropId: cropId,
            marketingYear: YEAR,
            locationId: LOCATION_KUMLUCA,
            producer: producer,
            windowStartDay: WINDOW_START,
            windowEndDay: WINDOW_END,
            planDeadlineDay: PLAN_DEADLINE,
            dailyCapacity: DAILY_CAPACITY,
            shelfLifeDays: SHELF_LIFE,
            storageClass: COLD_STORAGE,
            agreement: CitrusSeasonManager.ProducerAgreement({
                kind: CitrusSeasonManager.AgreementKind.HarvestShare,
                beneficiaryShareBps: 7_000,
                fixedFeeWei: 0
            })
        });
    }

    /// @dev `_seasonConfig` with another producer agreement (ADR-0013).
    function _feeConfig(uint16 cropId, CitrusSeasonManager.AgreementKind kind, uint16 bps, uint256 fee)
        internal
        view
        returns (CitrusSeasonManager.SeasonConfig memory cfg)
    {
        cfg = _seasonConfig(cropId);
        cfg.agreement =
            CitrusSeasonManager.ProducerAgreement({kind: kind, beneficiaryShareBps: bps, fixedFeeWei: fee});
    }

    /// @dev Lets the season manager pull `account`'s SIM for service fees.
    function _approveSimForFees(address account) internal {
        vm.prank(account);
        sim.approve(address(seasons), type(uint256).max);
    }

    function _openSeason(uint16 cropId) internal returns (uint256 seasonId) {
        vm.prank(admin);
        seasonId = seasons.openSeason(_seasonConfig(cropId));
    }

    /// @dev beginSnapshot -> snapshotBatch(all) -> finalizeSnapshot
    function _snapshot(uint256 seasonId, uint256[] memory treeIds) internal {
        vm.prank(admin);
        seasons.beginSnapshot(seasonId);
        seasons.snapshotBatch(seasonId, treeIds);
        vm.prank(admin);
        seasons.finalizeSnapshot(seasonId);
    }

    function _advanceTo(uint32 day) internal {
        vm.prank(admin);
        clock.advanceTo(day);
    }

    function _startHarvest(uint256 seasonId) internal {
        if (clock.today() <= PLAN_DEADLINE) _advanceTo(PLAN_DEADLINE + 1);
        vm.prank(admin);
        seasons.startHarvest(seasonId);
    }

    function _submit(uint256 seasonId, uint256 treeId, uint64 grams) internal returns (uint256 reportId) {
        vm.prank(producer);
        reportId =
            seasons.submitReport(seasonId, treeId, grams, GRADE_A, keccak256(abi.encode(treeId, grams)));
    }

    function _approve(uint256 reportId) internal {
        vm.prank(auditor);
        seasons.approveReport(reportId);
    }

    function _ids(uint256 a) internal pure returns (uint256[] memory ids) {
        ids = new uint256[](1);
        ids[0] = a;
    }

    function _ids(uint256 a, uint256 b) internal pure returns (uint256[] memory ids) {
        ids = new uint256[](2);
        ids[0] = a;
        ids[1] = b;
    }

    /// @dev One Washington tree owned by `owner`, snapshotted, planned on `day`, harvesting started.
    function _harvestingSeasonWithTree(address owner, uint256 treeId, uint32 day)
        internal
        returns (uint256 seasonId)
    {
        _mintTree(owner, treeId, WASHINGTON);
        seasonId = _openSeason(WASHINGTON);
        _snapshot(seasonId, _ids(treeId));
        vm.prank(owner);
        seasons.chooseHarvestDay(seasonId, treeId, day);
        _startHarvest(seasonId);
    }
}
