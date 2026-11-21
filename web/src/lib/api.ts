import createClient from "openapi-fetch";

import type { components, paths } from "../generated/api";
import { recordResponse } from "./chainState";

export type S = components["schemas"];

/** Same-origin `/api` (Vite proxies it to the FastAPI server), so the SIWE cookie just works. */
export const api = createClient<paths>({ baseUrl: "/api", credentials: "same-origin" });

// Every read says which chain state it reflects; keep the newest (and notice a chain reset).
api.use({
  onResponse({ response }) {
    recordResponse(response);
  },
});

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    /** Stable reason code when the API gives one (the exchange: `{detail: {code, message}}`). */
    readonly code?: string,
  ) {
    super(message);
  }
}

/** `detail` of a FastAPI error: a string, or `{code, message}` (exchange endpoints). */
export function errorDetail(error: unknown, fallback: string): { message: string; code?: string } {
  if (typeof error !== "object" || error === null || !("detail" in error)) return { message: fallback };
  const detail = error.detail;
  if (typeof detail === "object" && detail !== null && "code" in detail) {
    const code = String(detail.code);
    const message = "message" in detail && detail.message ? String(detail.message) : code;
    return { code, message };
  }
  return { message: String(detail) };
}

/** Largest page the API serves (`paging.PAGE_MAX`). */
export const PAGE_SIZE = 1000;
const NEXT_CURSOR = "X-Next-Cursor";

/** Fetches every page of a keyset-paginated list: the API sets `X-Next-Cursor` while more rows
 *  follow, and the next request passes it as `after`. */
export async function allPages<T>(
  fetchPage: (after: string | undefined) => Promise<{ data?: T[]; error?: unknown; response: Response }>,
): Promise<T[]> {
  const rows: T[] = [];
  let after: string | undefined;
  for (;;) {
    const result = await fetchPage(after);
    rows.push(...(await unwrap(Promise.resolve(result))));
    const next = result.response.headers.get(NEXT_CURSOR);
    if (!next) return rows;
    after = next;
  }
}

/** Unwraps an openapi-fetch result, throwing on non-2xx so TanStack Query sees an error. */
export async function unwrap<T>(
  promise: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await promise;
  if (error !== undefined || data === undefined) {
    const { message, code } = errorDetail(error, response.statusText);
    throw new ApiError(response.status, message, code);
  }
  return data;
}
