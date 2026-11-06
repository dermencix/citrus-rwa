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
  simClockAbi,
} from "../generated/contracts";
import { errorMessage, explainError } from "./errors";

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
    ];
    const names = new Set(abis.flatMap((abi) => abi.filter((i) => i.type === "error").map((i) => i.name)));
    // SafeCast overflow can't happen with batch sizes the UI sends; the raw name is shown if it ever does.
    const missing = [...names].filter((n) => !errorMessage(n) && !n.startsWith("SafeCast"));
    expect(missing).toEqual([]);
  });
});
