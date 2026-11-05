import { keccak256, toHex, zeroHash } from "viem";
import { useConnection, useReadContracts } from "wagmi";

import { useContracts } from "./config";

export const ROLES = ["DEFAULT_ADMIN_ROLE", "PRODUCER_ROLE", "AUDITOR_ROLE"] as const;
export type RoleName = (typeof ROLES)[number];

export const roleHash = (name: RoleName) =>
  name === "DEFAULT_ADMIN_ROLE" ? zeroHash : keccak256(toHex(name));

/** Season-manager roles of the connected account, read straight from the chain (no sign-in needed).
 *  Only drives menus; the contract enforces the real permission. */
export function useRoles(): Set<RoleName> {
  const { address } = useConnection();
  const { seasons } = useContracts();
  const { data } = useReadContracts({
    contracts: ROLES.map((role) => ({
      ...seasons,
      functionName: "hasRole" as const,
      args: [roleHash(role), address ?? "0x0000000000000000000000000000000000000000"] as const,
    })),
    query: { enabled: Boolean(address) },
  });
  return new Set(ROLES.filter((_, i) => data?.[i]?.result === true));
}
