/**
 * Local-only account switcher. Each Anvil account gets its own wagmi `mock` connector, which
 * forwards transactions and signatures to Anvil's unlocked accounts over RPC: no private key
 * ever reaches the browser. Only offered on chain 31337.
 */
import { type Address, getAddress } from "viem";
import { createConnector } from "wagmi";
import { mock } from "wagmi/connectors";

export const DEV_CHAIN_ID = 31337;

export type DevAccount = { key: string; label: string; hint: string; address: Address };

// Same order as contracts/script/DeployLocal.s.sol (Anvil's public test mnemonic).
export const DEV_ACCOUNTS: DevAccount[] = [
  {
    key: "admin",
    label: "Yönetici",
    hint: "Sezonlar, saat, mint",
    address: "0xf39fd6e51aad88f6f4ce6ab8827279cfffb92266",
  },
  {
    key: "producer",
    label: "Üretici",
    hint: "Bahçe, raporlar",
    address: "0x70997970c51812dc3a010c7d01b50e0d17dc79c8",
  },
  {
    key: "auditor",
    label: "Denetçi",
    hint: "Rapor onayı",
    address: "0x3c44cdddb6a900fa2b585dd299e03d12fa4293bc",
  },
  { key: "ayse", label: "Ayşe", hint: "Yatırımcı", address: "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65" },
  {
    key: "mehmet",
    label: "Mehmet",
    hint: "Yatırımcı",
    address: "0x9965507d1a55bcc2695c58ba16fb37d819b0a4dc",
  },
  { key: "buyer", label: "Alıcı", hint: "Trader", address: "0x976ea74026e726554db657fa54763abd0c3a0aa9" },
].map((a) => ({ ...a, address: getAddress(a.address) }));

export const devConnectorId = (account: DevAccount) => `dev-${account.key}`;

export function devConnectors() {
  return DEV_ACCOUNTS.map((account) => {
    const id = devConnectorId(account);
    return createConnector((config) => ({
      // defaultConnected: `mock` keeps its connected flag in memory only, so it would forget the
      // account on every page reload.
      ...mock({ accounts: [account.address], features: { reconnect: true, defaultConnected: true } })(config),
      id,
      name: account.label,
      // Only the last used dev account reconnects after a reload, not all six at once.
      async isAuthorized() {
        return (await config.storage?.getItem("recentConnectorId")) === id;
      },
    }));
  });
}

export function devAccountFor(address: string | undefined): DevAccount | undefined {
  if (!address) return undefined;
  return DEV_ACCOUNTS.find((a) => a.address.toLowerCase() === address.toLowerCase());
}
