import { describe, expect, it } from "vitest";

import { allPages, ApiError, errorDetail } from "./api";

const page = (data: number[], next?: string, status = 200) => ({
  data: status === 200 ? data : undefined,
  error: status === 200 ? undefined : { detail: "invalid cursor" },
  response: new Response(null, { status, headers: next ? { "X-Next-Cursor": next } : {} }),
});

describe("allPages", () => {
  it("follows the cursor until a page has none", async () => {
    const seen: (string | undefined)[] = [];
    const pages = new Map([
      [undefined, page([1, 2], "2")],
      ["2", page([3, 4], "4")],
      ["4", page([5])],
    ]);
    const rows = await allPages((after) => {
      seen.push(after);
      return Promise.resolve(pages.get(after) ?? page([], undefined, 422));
    });
    expect(rows).toEqual([1, 2, 3, 4, 5]);
    expect(seen).toEqual([undefined, "2", "4"]);
  });

  it("returns a single page without a cursor as is", async () => {
    expect(await allPages(() => Promise.resolve(page([])))).toEqual([]);
  });

  it("throws on an error page", async () => {
    await expect(allPages(() => Promise.resolve(page([], undefined, 422)))).rejects.toBeInstanceOf(ApiError);
  });
});

describe("errorDetail", () => {
  it("reads a string detail and the exchange's {code, message}", () => {
    expect(errorDetail({ detail: "not found" }, "x")).toEqual({ message: "not found" });
    expect(errorDetail({ detail: { code: "insufficient_sim", message: "low" } }, "x")).toEqual({
      code: "insufficient_sim",
      message: "low",
    });
    expect(errorDetail(undefined, "Bad Gateway")).toEqual({ message: "Bad Gateway" });
  });
});
