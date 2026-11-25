/**
 * The terminal's honesty labels (M8.6, ADR-0012): one wording for each kind of number that is not
 * a plain fact of the chain. A model that was not validated is never called "AI"
 * (`honesty.test.ts` checks the interface's texts).
 */
import type { Tone } from "../components/ui";

export type Honesty = "simulation" | "bot" | "forecast" | "unvalidated" | "measured";

export const HONESTY: Record<Honesty, { label: string; tone: Tone; hint: string }> = {
  simulation: {
    label: "Simülasyon içinde",
    tone: "neutral",
    hint: "Sonuç simülasyonun içinde geçerlidir; gerçek piyasa için bir iddia değildir",
  },
  bot: {
    label: "Simülasyon botu",
    tone: "blue",
    hint: "Kuralları belli bir program; kararları simülasyon içinde",
  },
  forecast: {
    label: "Tahmin: doğrulamada seçilen model",
    tone: "blue",
    hint: "Hal referansının tahmini; model yalnızca doğrulama dönemine bakılarak seçildi, as-of",
  },
  unvalidated: {
    label: "Doğrulanmamış kural modeli",
    tone: "amber",
    hint: "Kural tabanlı; gerçek kayıplarla doğrulanmadı",
  },
  measured: {
    label: "Yalnız ölçülür",
    tone: "neutral",
    hint: "Bir kurala bağlı değil; hiçbir karar bu ölçüye göre verilmez",
  },
};

/** Whether an actor kind (`ActorOut.kind`) is a simulation bot. */
export function isBot(kind: string | null | undefined): boolean {
  return kind === "bot" || kind === "market_maker";
}
