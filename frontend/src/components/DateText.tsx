import { formatKolkataDate } from "./dateTextUtils";

type DateTextProps = { value: string | null | undefined; relativeLabel?: string };

export function DateText({ value, relativeLabel }: DateTextProps) {
  const exact = formatKolkataDate(value);
  if (exact === "Date unavailable") return <time>{exact}</time>;
  return <time dateTime={value ?? undefined} title={relativeLabel ? exact : undefined}>{relativeLabel ?? exact}</time>;
}
