import { createContext, useContext } from "react";
import { type Address, type Chain, defineChain, getAddress } from "viem";
import { createConfig, http } from "wagmi";
import { injected } from "wagmi/connectors";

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
import { type S, api, unwrap } from "./api";
import { DEV_CHAIN_ID, devConnectors, setDevAccounts } from "./connectors";

export type AppConfig = S["ConfigOut"];

export async function loadConfig(): Promise<AppConfig> {
  return unwrap(api.GET("/config"));
}

export function makeChain(cfg: AppConfig): Chain {
  return defineChain({
    id: cfg.chain_id,
    name: cfg.chain_id === DEV_CHAIN_ID ? "Citrus Anvil" : `Citrus ${cfg.chain_id}`,
    nativeCurrency: { name: "Ether", symbol: "ETH", decimals: 18 },
    rpcUrls: { default: { http: [cfg.rpc_url] } },
  });
}

export function makeWagmiConfig(cfg: AppConfig) {
  const chain = makeChain(cfg);
  setDevAccounts(chain.id === DEV_CHAIN_ID ? cfg.actors : []);
  return createConfig({
    chains: [chain],
    connectors: [...(chain.id === DEV_CHAIN_ID ? devConnectors() : []), injected()],
    transports: { [chain.id]: http(cfg.rpc_url) },
  });
}

/** Contract address + ABI pairs, ready to spread into wagmi/viem calls. */
export function makeContracts(cfg: AppConfig) {
  const at = (name: string): Address => {
    const address = cfg.contracts[name];
    if (!address) throw new Error(`missing contract address: ${name}`);
    return getAddress(address);
  };
  return {
    clock: { address: at("SimClock"), abi: simClockAbi },
    sim: { address: at("MockSIM"), abi: mockSimAbi },
    trees: { address: at("CitrusTreeNFT"), abi: citrusTreeNftAbi },
    harvest: { address: at("CitrusHarvestToken"), abi: citrusHarvestTokenAbi },
    seasons: { address: at("CitrusSeasonManager"), abi: citrusSeasonManagerAbi },
    market: { address: at("CitrusMarketplace"), abi: citrusMarketplaceAbi },
    hal: { address: at("HalBuyer"), abi: halBuyerAbi },
    feed: { address: at("CitrusPriceFeed"), abi: citrusPriceFeedAbi },
    spot: { address: at("CitrusSpotSettlement"), abi: citrusSpotSettlementAbi },
  } as const;
}

export type Contracts = ReturnType<typeof makeContracts>;

export const ContractsContext = createContext<{ config: AppConfig; contracts: Contracts } | null>(null);

export function useAppConfig() {
  const value = useContext(ContractsContext);
  if (!value) throw new Error("ContractsContext missing");
  return value;
}

export function useContracts(): Contracts {
  return useAppConfig().contracts;
}
