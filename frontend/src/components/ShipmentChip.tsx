import { Check, Info, Package, type LucideIcon } from "lucide-react";

type ShipmentState = "processing" | "in_transit" | "delivered";
const SHIPMENT_STYLE: Record<ShipmentState, { label: string; tone: string; icon: LucideIcon }> = {
  processing: { label: "Processing", tone: "warning", icon: Package },
  in_transit: { label: "In transit", tone: "info", icon: Info },
  delivered: { label: "Delivered", tone: "success", icon: Check },
};

export function ShipmentChip({ status }: { status: string }) {
  const known = Object.hasOwn(SHIPMENT_STYLE, status)
    ? SHIPMENT_STYLE[status as ShipmentState]
    : undefined;
  const style = known ?? { label: status || "Unknown", tone: "neutral", icon: Package };
  const Icon = style.icon;
  return <span className={`status-chip status-chip--${style.tone}`}>
    <Icon size={14} aria-hidden="true" /> <span>{style.label}</span>
  </span>;
}
