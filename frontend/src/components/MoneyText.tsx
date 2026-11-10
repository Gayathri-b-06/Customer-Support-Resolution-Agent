type MoneyTextProps = { paise: unknown; decimals?: boolean; className?: string };

export function MoneyText({ paise, decimals = false, className }: MoneyTextProps) {
  if (typeof paise !== "number" || !Number.isSafeInteger(paise) || paise < 0) {
    return <span className={className} aria-label="Amount unavailable">—</span>;
  }
  const rupees = Math.floor(paise / 100);
  const cents = paise % 100;
  const groupedRupees = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(rupees);
  const amount = decimals ? `₹${groupedRupees}.${String(cents).padStart(2, "0")}` : `₹${groupedRupees}`;
  return <span className={className} style={{ fontVariantNumeric: "tabular-nums" }}>{amount}</span>;
}
