/**
 * The one check every API-writing form goes through: the SIWE session must belong to the wallet
 * that is selected right now. Otherwise a request would be written under another account than
 * the one the UI shows. (The API still enforces its own authorization; this keeps the UI honest.)
 *
 * A session left over from another account is shown as stale, not ended: it is the server's
 * single cookie, and switching back to that account makes it valid again without a new signature.
 */
import { useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { useConfig, useConnection } from "wagmi";
import { getConnection } from "wagmi/actions";

import { ApiSessionError, apiSessionMessage } from "./errors";
import { ME_KEY, fetchMe, useMe } from "./queries";

export type ApiSessionStatus =
  | { kind: "ok"; address: string }
  | { kind: "no-wallet" }
  | { kind: "none"; wallet: string }
  | { kind: "stale"; wallet: string; session: string };

/** Pure comparison (addresses are compared case-insensitively). */
export function apiSessionStatus(
  sessionAddress: string | null | undefined,
  walletAddress: string | null | undefined,
): ApiSessionStatus {
  if (!walletAddress) return { kind: "no-wallet" };
  if (!sessionAddress) return { kind: "none", wallet: walletAddress };
  if (sessionAddress.toLowerCase() !== walletAddress.toLowerCase()) {
    return { kind: "stale", wallet: walletAddress, session: sessionAddress };
  }
  return { kind: "ok", address: walletAddress };
}

/** Throws `ApiSessionError` unless the session belongs to the wallet. */
export function assertApiSession(status: ApiSessionStatus): void {
  if (status.kind !== "ok") throw new ApiSessionError(status);
}

export function useApiSession() {
  const config = useConfig();
  const { address } = useConnection();
  const me = useMe();
  const queryClient = useQueryClient();
  const status = apiSessionStatus(me.data?.address, address);

  /** Call right before an API write: re-reads the session and the wallet (not the last render's
   *  values) and throws `ApiSessionError` on any mismatch, so the request is never sent. */
  const ensure = useCallback(async () => {
    const session = await queryClient.fetchQuery({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: 0 });
    assertApiSession(apiSessionStatus(session?.address, getConnection(config).address));
  }, [config, queryClient]);

  return {
    status,
    ready: status.kind === "ok",
    /** Turkish explanation when not ready; undefined while the session is still loading. */
    message: status.kind === "ok" || me.isPending ? undefined : apiSessionMessage(status),
    ensure,
  };
}
