/**
 * Local-only account switcher. Each Anvil account gets its own wagmi `mock` connector, which
 * forwards transactions and signatures to Anvil's unlocked accounts over RPC: no private key
 * ever reaches the browser. Only offered on chain 31337.
 *
 * The accounts come from the loaded scenario (GET /config -> actors), so a 100-tree scenario
 * shows its investors too. Labels only: permissions come from on-chain roles.
 */
import { type Address, getAddress } from "viem";
import { createConnector } from "wagmi";
import { mock } from "wagmi/connectors";

export const DEV_CHAIN_ID = 31337;

export type DevAccount = { key: string; label: string; hint: string; address: Address };

let devAccounts: DevAccount[] = [];

/** Called once at startup with the scenario's actors. */
export function setDevAccounts(actors: { key: string; label: string; hint: string; address: string }[]) {
  devAccounts = actors.map((a) => ({ ...a, address: getAddress(a.address) }));
}

export const getDevAccounts = (): readonly DevAccount[] => devAccounts;

export const devAccountByKey = (key: string) => devAccounts.find((a) => a.key === key);

export const devConnectorId = (account: DevAccount) => `dev-${account.key}`;

export function devConnectors() {
  return devAccounts.map((account) => {
    const id = devConnectorId(account);
    return createConnector((config) => ({
      // defaultConnected: `mock` keeps its connected flag in memory only, so it would forget the
      // account on every page reload.
      ...mock({ accounts: [account.address], features: { reconnect: true, defaultConnected: true } })(config),
      id,
      name: account.label,
      // Only the last used dev account reconnects after a reload, not all of them at once.
      async isAuthorized() {
        return (await config.storage?.getItem("recentConnectorId")) === id;
      },
    }));
  });
}

export function devAccountFor(address: string | undefined): DevAccount | undefined {
  if (!address) return undefined;
  return devAccounts.find((a) => a.address.toLowerCase() === address.toLowerCase());
}
