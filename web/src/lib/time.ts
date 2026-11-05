import { useClock } from "./queries";

const FORMAT = new Intl.DateTimeFormat("tr-TR", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

/** Maps SimClock day indexes to calendar dates using the scenario start the API reports. */
export function useSimCalendar() {
  const { data } = useClock();
  const today = data?.day ?? 0;
  const start = data?.date
    ? new Date(new Date(`${data.date}T00:00:00Z`).getTime() - today * 86_400_000)
    : undefined;
  const dateOf = (day: number) => (start ? new Date(start.getTime() + day * 86_400_000) : undefined);
  const formatDay = (day: number) => {
    const d = dateOf(day);
    return d ? `Gün ${day} · ${FORMAT.format(d)}` : `Gün ${day}`;
  };
  const shortDay = (day: number) => {
    const d = dateOf(day);
    return d
      ? d.toLocaleDateString("tr-TR", { day: "numeric", month: "short", timeZone: "UTC" })
      : String(day);
  };
  return { today, dateOf, formatDay, shortDay, ready: Boolean(data) };
}
