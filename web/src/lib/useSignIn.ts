import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { useConfig, useConnection } from "wagmi";
import { signMessage } from "wagmi/actions";

import { api, unwrap } from "./api";
import { explainError } from "./errors";
import { buildSiweMessage } from "./siwe";

/** Sign-In with Ethereum: the wallet signs a server nonce, the API answers with a session cookie. */
export function useSignIn() {
  const config = useConfig();
  const { address } = useConnection();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  const signIn = useCallback(async () => {
    if (!address) return;
    setBusy(true);
    setError(undefined);
    try {
      const nonce = await unwrap(api.GET("/auth/nonce"));
      const now = new Date();
      const message = buildSiweMessage({
        domain: nonce.domain,
        address,
        statement: "Citrus simülasyonuna giriş. Bu imza işlem göndermez ve ücret ödetmez.",
        uri: nonce.uri,
        chainId: nonce.chain_id,
        nonce: nonce.nonce,
        issuedAt: now,
        expirationTime: new Date(now.getTime() + 5 * 60_000),
      });
      const signature = await signMessage(config, { message });
      await unwrap(api.POST("/auth/verify", { body: { message, signature } }));
    } catch (e) {
      setError(explainError(e).message);
    } finally {
      setBusy(false);
      await queryClient.invalidateQueries({ queryKey: ["api", "me"] });
    }
  }, [address, config, queryClient]);

  const signOut = useCallback(async () => {
    await api.POST("/auth/logout");
    await queryClient.invalidateQueries({ queryKey: ["api", "me"] });
  }, [queryClient]);

  return { signIn, signOut, busy, error };
}
