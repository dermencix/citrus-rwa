import createClient from "openapi-fetch";

import type { components, paths } from "../generated/api";

export type S = components["schemas"];

/** Same-origin `/api` (Vite proxies it to the FastAPI server), so the SIWE cookie just works. */
export const api = createClient<paths>({ baseUrl: "/api", credentials: "same-origin" });

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

/** Unwraps an openapi-fetch result, throwing on non-2xx so TanStack Query sees an error. */
export async function unwrap<T>(
  promise: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await promise;
  if (error !== undefined || data === undefined) {
    const detail =
      typeof error === "object" && error !== null && "detail" in error
        ? String(error.detail)
        : response.statusText;
    throw new ApiError(response.status, detail);
  }
  return data;
}
