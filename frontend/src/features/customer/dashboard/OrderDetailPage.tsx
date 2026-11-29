import { useEffect, useRef } from "react";
import { useParams } from "react-router-dom";
import { Card } from "../../../components/Card";
import { DateText } from "../../../components/DateText";
import { MoneyText } from "../../../components/MoneyText";
import { ShipmentChip } from "../../../components/ShipmentChip";
import { useOrder } from "../../../api/hooks";
import { CustomerError, CustomerNotFound, CustomerSkeleton, FocusableHeading } from "../customerScreenSupport";
import { isNeutralRecordDenial, useDelayedSkeleton } from "../customerScreenUtils";

export function OrderDetailPage() {
  const { orderId } = useParams();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const order = useOrder(orderId ?? "", orderId !== undefined);
  const showSkeleton = useDelayedSkeleton(order.isPending);
  useEffect(() => { if (order.data) headingRef.current?.focus(); }, [order.data]);

  if (showSkeleton) return <CustomerSkeleton label="Loading order details" />;
  if (order.isError) return isNeutralRecordDenial(order.error) ? <CustomerNotFound /> : <CustomerError retry={() => { void order.refetch(); }} />;
  if (!order.data) return null;

  return <div className="customer-page">
    <FocusableHeading headingRef={headingRef}>Order {order.data.display_id}</FocusableHeading>
    <Card title="Shipment information">
      <dl className="customer-detail-list">
        <div><dt>Status</dt><dd><ShipmentChip status={order.data.shipment_status} /></dd></div>
        {order.data.delivered_at && <div><dt>Delivered</dt><dd><DateText value={order.data.delivered_at} /></dd></div>}
        <div><dt>Estimated delivery</dt><dd><DateText value={order.data.estimated_delivery} /></dd></div>
        <div><dt>Paid amount</dt><dd><MoneyText paise={order.data.paid_amount_minor} /></dd></div>
      </dl>
    </Card>
    <Card title="Items">
      <table className="customer-order-items"><thead><tr><th>Product</th><th>Quantity</th><th>Paid</th></tr></thead>
        <tbody>{order.data.items.map((item, index) => <tr key={`${item.product_name}-${index}`}><td>{item.product_name}</td><td>{item.quantity}</td><td><MoneyText paise={item.paid_amount_minor} /></td></tr>)}</tbody>
      </table>
    </Card>
  </div>;
}
