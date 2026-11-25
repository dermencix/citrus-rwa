import { describe, expect, it } from "vitest";

import { HONESTY, isBot } from "./honesty";

// Every source of the interface, as text (Vite reads them; generated code is not ours).
const SOURCES = import.meta.glob<string>(["../**/*.{ts,tsx}", "!../**/*.test.ts", "!../generated/**"], {
  query: "?raw",
  import: "default",
  eager: true,
});

describe("honesty labels", () => {
  it("never call a model AI (ADR-0012, M8.6)", () => {
    expect(Object.keys(SOURCES).length).toBeGreaterThan(50);
    const hits = Object.entries(SOURCES).flatMap(([path, text]) =>
      text
        .split("\n")
        .map((line, i) => ({ line, at: `${path}:${i + 1}` }))
        // What a user can read: code comments may name the M10 AI trader.
        .filter(({ line }) => !/^\s*(\/\/|\/?\*)/.test(line))
        .filter(({ line }) => /\bAI\b|yapay zek[aâ]/i.test(line))
        .map(({ at }) => at),
    );
    expect(hits).toEqual([]);
  });

  it("have one wording each", () => {
    const labels = Object.values(HONESTY).map((h) => h.label);
    expect(new Set(labels).size).toBe(labels.length);
    expect(HONESTY.unvalidated.label).toBe("Doğrulanmamış kural modeli"); // the E2E reads it
  });

  it("know a bot by its actor kind", () => {
    expect([isBot("bot"), isBot("market_maker"), isBot(null), isBot(undefined)]).toEqual([
      true,
      true,
      false,
      false,
    ]);
  });
});
