/**
 * EIP-4361 message builder. Must produce exactly what backend/citrus/auth/siwe.py parses
 * (SiweMessage.to_text uses the same layout).
 */
import { getAddress } from "viem";

export type SiweFields = {
  domain: string;
  address: string;
  statement?: string;
  uri: string;
  chainId: number;
  nonce: string;
  issuedAt: Date;
  expirationTime?: Date;
};

const iso = (d: Date) => d.toISOString();

export function buildSiweMessage(f: SiweFields): string {
  const lines = [`${f.domain} wants you to sign in with your Ethereum account:`, getAddress(f.address), ""];
  if (f.statement) lines.push(f.statement, "");
  lines.push(
    `URI: ${f.uri}`,
    "Version: 1",
    `Chain ID: ${f.chainId}`,
    `Nonce: ${f.nonce}`,
    `Issued At: ${iso(f.issuedAt)}`,
  );
  if (f.expirationTime) lines.push(`Expiration Time: ${iso(f.expirationTime)}`);
  return lines.join("\n");
}
