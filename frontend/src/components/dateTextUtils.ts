export function formatKolkataDate(value: string | null | undefined): string {
  if (typeof value !== "string" || value.trim() === "") return "Date unavailable";
  if (!/T.*(?:Z|[+-]\d{2}:\d{2})$/i.test(value)) return "Date unavailable";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Date unavailable";
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Kolkata", month: "short", day: "numeric", year: "numeric",
    hour: "numeric", minute: "2-digit", hour12: true,
  }).formatToParts(date);
  const part = (type: Intl.DateTimeFormatPartTypes) => parts.find((item) => item.type === type)?.value ?? "";
  return `${part("month")} ${part("day")}, ${part("year")}, ${part("hour")}:${part("minute")} ${part("dayPeriod")}`;
}

export function formatKolkataCalendarDate(value: string | null | undefined): string {
  if (typeof value !== "string" || value.trim() === "") return "Date unavailable";
  if (!/T.*(?:Z|[+-]\d{2}:\d{2})$/i.test(value)) return "Date unavailable";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Date unavailable";
  return new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Kolkata",
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(date);
}
