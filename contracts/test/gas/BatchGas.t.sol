// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Vm} from "forge-std/Vm.sol";
import {CitrusTestBase} from "../utils/CitrusTestBase.sol";
import {CitrusSeasonManager} from "../../src/CitrusSeasonManager.sol";

/// @notice Gas of single vs batch calls for 1, 5, 10 and 50 items (ADR-0011). Not a correctness test:
///         it records values with `vm.snapshotValue` into `snapshots/BatchGas.json`, which is
///         committed so changes show up in review. Per transaction the total adds the 21,000 base fee
///         and the calldata fee (EIP-2028: 4 gas per zero byte, 16 per non-zero byte) to the execution
///         gas, so single calls pay the base fee n times and a batch once.
contract BatchGas is CitrusTestBase {
    string internal constant GROUP = "BatchGas";
    uint256 internal constant BASE_FEE = 21_000;
    uint256 internal constant MAX = 50;

    uint256[] internal sizes;

    function setUp() public override {
        super.setUp();
        sizes = [uint256(1), 5, 10, 50];
    }

    // ---------------------------------------------------------------------
    // Measurement helpers
    // ---------------------------------------------------------------------

    function _calldataGas(bytes memory data) internal pure returns (uint256 gas) {
        for (uint256 i = 0; i < data.length; ++i) {
            gas += data[i] == 0 ? 4 : 16;
        }
    }

    /// @dev One transaction from `from`: execution gas of the call plus base and calldata fees.
    function _tx(address from, bytes memory data) internal returns (uint256) {
        vm.prank(from);
        (bool ok, bytes memory ret) = address(seasons).call(data);
        if (!ok) {
            assembly {
                revert(add(ret, 32), mload(ret))
            }
        }
        Vm.Gas memory g = vm.lastCallGas();
        return g.gasTotalUsed + BASE_FEE + _calldataGas(data);
    }

    function _record(string memory op, uint256 n, uint256 single, uint256 batch) internal {
        string memory size = vm.toString(n);
        vm.snapshotValue(GROUP, string.concat(op, "_single_", size, "_total"), single);
        vm.snapshotValue(GROUP, string.concat(op, "_batch_", size, "_total"), batch);
        vm.snapshotValue(GROUP, string.concat(op, "_single_", size, "_per_item"), single / n);
        vm.snapshotValue(GROUP, string.concat(op, "_batch_", size, "_per_item"), batch / n);
        // Saving in basis points of the single-call total (negative: the batch costs more).
        vm.snapshotValue(
            GROUP,
            string.concat(op, "_saving_", size, "_bps"),
            single > batch ? (single - batch) * 10_000 / single : 0
        );
    }

    /// @dev Batch-only operations (no single-call variant, ADR-0013).
    function _recordBatch(string memory op, uint256 n, uint256 batch) internal {
        string memory size = vm.toString(n);
        vm.snapshotValue(GROUP, string.concat(op, "_batch_", size, "_total"), batch);
        vm.snapshotValue(GROUP, string.concat(op, "_batch_", size, "_per_item"), batch / n);
    }

    /// @dev 50 Washington trees for Ayse in one Locked season (window 90..120, 2 trees a day).
    function _season() internal returns (uint256 seasonId) {
        uint256[] memory ids = new uint256[](MAX);
        for (uint256 i = 0; i < MAX; ++i) {
            ids[i] = i + 1;
            _mintTree(ayse, i + 1, WASHINGTON);
        }
        seasonId = _openSeason(WASHINGTON);
        _snapshot(seasonId, ids);
    }

    function _plan(uint256 n) internal pure returns (uint256[] memory ids, uint32[] memory harvestDays) {
        ids = new uint256[](n);
        harvestDays = new uint32[](n);
        for (uint256 i = 0; i < n; ++i) {
            ids[i] = i + 1;
            harvestDays[i] = uint32(90 + i / 2);
        }
    }

    // ---------------------------------------------------------------------
    // Benchmarks
    // ---------------------------------------------------------------------

    function test_Gas_ChooseHarvestDays() public {
        uint256 seasonId = _season();
        for (uint256 k = 0; k < sizes.length; ++k) {
            uint256 n = sizes[k];
            (uint256[] memory ids, uint32[] memory harvestDays) = _plan(n);
            uint256 state = vm.snapshotState();
            uint256 single;
            for (uint256 i = 0; i < n; ++i) {
                single += _tx(
                    ayse, abi.encodeCall(seasons.chooseHarvestDay, (seasonId, ids[i], harvestDays[i]))
                );
            }
            vm.revertToState(state);
            uint256 batch = _tx(ayse, abi.encodeCall(seasons.chooseHarvestDays, (seasonId, ids, harvestDays)));
            vm.revertToState(state);
            _record("plan", n, single, batch);
        }
    }

    function test_Gas_ProducerSetHarvestDays() public {
        uint256 seasonId = _season();
        _advanceTo(PLAN_DEADLINE + 1);
        for (uint256 k = 0; k < sizes.length; ++k) {
            uint256 n = sizes[k];
            (uint256[] memory ids, uint32[] memory harvestDays) = _plan(n);
            uint256 state = vm.snapshotState();
            uint256 single;
            for (uint256 i = 0; i < n; ++i) {
                single += _tx(
                    producer,
                    abi.encodeCall(seasons.producerSetHarvestDay, (seasonId, ids[i], harvestDays[i]))
                );
            }
            vm.revertToState(state);
            uint256 batch =
                _tx(producer, abi.encodeCall(seasons.producerSetHarvestDays, (seasonId, ids, harvestDays)));
            vm.revertToState(state);
            _record("producer", n, single, batch);
        }
    }

    function test_Gas_ClaimBatch() public {
        // 50 lots: one tree a week (distinct harvest weeks), a long shelf life so none expires.
        uint256[] memory ids = new uint256[](MAX);
        uint32[] memory harvestDays = new uint32[](MAX);
        for (uint256 i = 0; i < MAX; ++i) {
            ids[i] = i + 1;
            harvestDays[i] = uint32(91 + 7 * i);
            _mintTree(ayse, i + 1, WASHINGTON);
        }
        CitrusSeasonManager.SeasonConfig memory cfg = _seasonConfig(WASHINGTON);
        cfg.windowEndDay = 91 + 7 * 49;
        cfg.shelfLifeDays = 1_000;
        vm.prank(admin);
        uint256 seasonId = seasons.openSeason(cfg);
        _snapshot(seasonId, ids);
        vm.prank(ayse);
        seasons.chooseHarvestDays(seasonId, ids, harvestDays);
        _startHarvest(seasonId);
        _advanceTo(harvestDays[MAX - 1]);
        uint256[] memory lots = new uint256[](MAX);
        for (uint256 i = 0; i < MAX; ++i) {
            uint256 reportId = _submit(seasonId, ids[i], 40_000);
            _approve(reportId);
            lots[i] = seasons.getReport(reportId).lotId;
        }

        for (uint256 k = 0; k < sizes.length; ++k) {
            uint256 n = sizes[k];
            uint256[] memory chosen = new uint256[](n);
            for (uint256 i = 0; i < n; ++i) {
                chosen[i] = lots[i];
            }
            uint256 state = vm.snapshotState();
            uint256 single;
            for (uint256 i = 0; i < n; ++i) {
                single += _tx(ayse, abi.encodeCall(seasons.claim, (chosen[i], ayse)));
            }
            vm.revertToState(state);
            uint256 batch = _tx(ayse, abi.encodeCall(seasons.claimBatch, (chosen, ayse)));
            vm.revertToState(state);
            _record("claim", n, single, batch);
        }
    }

    /// Service fees (M11): one SIM transfer per call, a flag and an event per tree.
    function test_Gas_PayServiceFees() public {
        uint256[] memory ids = new uint256[](MAX);
        for (uint256 i = 0; i < MAX; ++i) {
            ids[i] = i + 1;
            _mintTree(ayse, i + 1, WASHINGTON);
        }
        vm.prank(admin);
        uint256 seasonId = seasons.openSeason(
            _feeConfig(WASHINGTON, CitrusSeasonManager.AgreementKind.FixedFee, 10_000, FEE)
        );
        _snapshot(seasonId, ids);
        _approveSimForFees(ayse);

        for (uint256 k = 0; k < sizes.length; ++k) {
            uint256 n = sizes[k];
            uint256[] memory chosen = new uint256[](n);
            for (uint256 i = 0; i < n; ++i) {
                chosen[i] = ids[i];
            }
            uint256 state = vm.snapshotState();
            uint256 batch = _tx(ayse, abi.encodeCall(seasons.payServiceFees, (seasonId, chosen)));
            vm.revertToState(state);
            _recordBatch("pay_fees", n, batch);
        }
    }

    /// One approval each (every one creates its lot): harvest share, hybrid with the fee paid, hybrid
    /// with the share forfeited.
    function test_Gas_ApproveReport() public {
        _mintTree(ayse, 1, WASHINGTON);
        _mintTree(ayse, 2, WASHINGTON);
        _mintTree(ayse, 3, VALENCIA);
        vm.prank(admin);
        uint256 feeSeason =
            seasons.openSeason(_feeConfig(WASHINGTON, CitrusSeasonManager.AgreementKind.Hybrid, 7_000, FEE));
        uint256 shareSeason = _openSeason(VALENCIA);
        _snapshot(feeSeason, _ids(1, 2));
        _snapshot(shareSeason, _ids(3));
        _approveSimForFees(ayse);
        vm.startPrank(ayse);
        seasons.payServiceFees(feeSeason, _ids(1));
        seasons.chooseHarvestDay(feeSeason, 1, 100);
        seasons.chooseHarvestDay(feeSeason, 2, 100);
        seasons.chooseHarvestDay(shareSeason, 3, 100);
        vm.stopPrank();
        _startHarvest(feeSeason);
        _startHarvest(shareSeason);
        _advanceTo(100);
        uint256 paid = _submit(feeSeason, 1, 50_000);
        uint256 forfeit = _submit(feeSeason, 2, 50_000);
        uint256 share = _submit(shareSeason, 3, 50_000);

        string[3] memory names = ["approve_share", "approve_fee_paid", "approve_fee_forfeit"];
        uint256[3] memory reports = [share, paid, forfeit];
        for (uint256 i = 0; i < 3; ++i) {
            uint256 state = vm.snapshotState();
            uint256 gas = _tx(auditor, abi.encodeCall(seasons.approveReport, (reports[i])));
            vm.revertToState(state);
            vm.snapshotValue(GROUP, names[i], gas);
        }
    }
}
