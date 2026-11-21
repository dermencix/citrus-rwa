import { BaseError, ContractFunctionRevertedError, UserRejectedRequestError, encodeErrorResult } from "viem";
import { describe, expect, it } from "vitest";

import {
  citrusHarvestTokenAbi,
  citrusMarketplaceAbi,
  citrusSeasonManagerAbi,
  citrusTreeNftAbi,
  mockSimAbi,
  halBuyerAbi,
  citrusPriceFeedAbi,
  citrusSpotSettlementAbi,
  simClockAbi,
} from "../generated/contracts";
import { ApiError } from "./api";
import { EXCHANGE_MESSAGES, errorMessage, explainError } from "./errors";

describe("explainError", () => {
  it("maps a decoded custom error to its Turkish message", () => {
    const data = encodeErrorResult({
      abi: citrusSeasonManagerAbi,
      errorName: "PlanDeadlinePassed",
      args: [80, 81],
    });
    const reverted = new ContractFunctionRevertedError({
      abi: citrusSeasonManagerAbi,
      data,
      functionName: "chooseHarvestDay",
    });
    const wrapped = new BaseError("simulation failed", { cause: reverted });
    expect(explainError(wrapped)).toEqual({
      errorName: "PlanDeadlinePassed",
      message: "Hasat günü seçim süresi doldu",
    });
  });

  it("recognises a rejected signature", () => {
    const rejected = new UserRejectedRequestError(new Error("user said no"));
    expect(explainError(new BaseError("x", { cause: rejected })).message).toBe("İmza reddedildi");
  });

  it("has a message for every custom error the contracts declare", () => {
    const abis = [
      citrusSeasonManagerAbi,
      citrusMarketplaceAbi,
      citrusHarvestTokenAbi,
      citrusTreeNftAbi,
      mockSimAbi,
      simClockAbi,
      halBuyerAbi,
      citrusPriceFeedAbi,
      citrusSpotSettlementAbi,
    ];
    const names = new Set(abis.flatMap((abi) => abi.filter((i) => i.type === "error").map((i) => i.name)));
    // SafeCast overflow can't happen with batch sizes the UI sends; the raw name is shown if it ever does.
    const missing = [...names].filter((n) => !errorMessage(n) && !n.startsWith("SafeCast"));
    expect(missing).toEqual([]);
  });
});

describe("exchange API reasons", () => {
  // The engine's reject codes (engine/src/engine.rs Reject::code) and the API's own checks
  // (backend/citrus/exchange/checks.py, routers/exchange.py) that a trader can run into.
  const codes = [
    "invalid_side",
    "invalid_price_tick",
    "order_too_small",
    "value_overflow",
    "invalid_signature",
    "duplicate_order",
    "cancelled_on_chain",
    "stale_epoch",
    "order_expired",
    "unknown_lot",
    "lot_closed",
    "lot_not_active",
    "post_only_would_cross",
    "insufficient_lot_balance",
    "lot_not_approved",
    "insufficient_sim",
    "sim_not_approved",
    "unknown_order",
    "order_not_open",
    "engine_unavailable",
    "out_of_range",
  ];

  it("has a Turkish message for every code", () => {
    expect(codes.filter((c) => !EXCHANGE_MESSAGES[c])).toEqual([]);
  });

  it("explains an API error by its code", () => {
    const e = new ApiError(422, "SIM balance does not cover", "insufficient_sim");
    expect(explainError(e)).toEqual({
      errorName: "insufficient_sim",
      message: EXCHANGE_MESSAGES.insufficient_sim,
    });
    expect(explainError(new ApiError(422, "raw", "something_new")).message).toBe("raw");
  });
});
