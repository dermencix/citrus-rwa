import { defineConfig } from "@wagmi/cli";
import { foundry } from "@wagmi/cli/plugins";

// ABIs only: addresses come from the API at runtime (GET /config), so redeploys need no rebuild.
export default defineConfig({
  out: "src/generated/contracts.ts",
  plugins: [
    foundry({
      project: "../contracts",
      forge: { build: false },
      include: [
        "SimClock.sol/**",
        "MockSIM.sol/**",
        "CitrusTreeNFT.sol/**",
        "CitrusHarvestToken.sol/**",
        "CitrusSeasonManager.sol/**",
        "CitrusMarketplace.sol/**",
        "HalBuyer.sol/**",
        "CitrusPriceFeed.sol/**",
        "CitrusSpotSettlement.sol/**",
      ],
    }),
  ],
});
