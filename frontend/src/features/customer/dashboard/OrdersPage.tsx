import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { DataColumn } from "../../../components/DataTable";
import { Card } from "../../../components/Card";
import { DataTable } from "../../../components/DataTable";
import { DateText } from "../../../components/DateText";
import { EmptyState } from "../../../components/EmptyState";
import { Pagination } from "../../../components/Pagination";
import { ShipmentChip } from "../../../components/ShipmentChip";
import { useOrders } from "../../../api/hooks";
import { CustomerError, CustomerSkeleton, FocusableHeading } from "../customerScreenSupport";
import { useDelayedSkeleton } from "../customerScreenUtils";

const PAGE_SIZE = 10;

export function OrdersPage() {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [page, setPage] = useState(1);
  const orders = useOrders({ limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE });
  const showSkeleton = useDelayedSkeleton(orders.isPending);
  useEffect(() => { headingRef.current?.focus(); }, []);

  if (showSkeleton) return <CustomerSkeleton label="Loading orders" />;
  if (orders.isError) return <CustomerError retry={() => { void orders.refetch(); }} />;
  if (!orders.data) return null;
  if (orders.data.total === 0) return <EmptyState title="No orders yet" detail="Your orders will appear here." />;

  const columns: readonly DataColumn<(typeof orders.data.items)[number]>[] = [
    { key: "id", header: "Order ID", render: (order) => <Link className="customer-row-link" to={`/orders/${encodeURIComponent(order.display_id)}`}>{order.display_id}</Link> },
    { key: "product", header: "Product", render: (order) => order.items.map((item) => item.product_name).join(", ") },
    { key: "shipment", header: "Shipment", render: (order) => <ShipmentChip status={order.shipment_status} /> },
    { key: "date", header: "Delivery date", render: (order) => <DateText value={order.delivered_at ?? order.estimated_delivery} /> },
    { key: "action", header: "Action", render: (order) => <Link to={`/orders/${encodeURIComponent(order.display_id)}`}>View details</Link> },
  ];
  const totalPages = Math.ceil(orders.data.total / PAGE_SIZE);
  return <div className="customer-page">
    <FocusableHeading headingRef={headingRef}>My orders</FocusableHeading>
    <Card title="Orders"><DataTable columns={columns} rows={orders.data.items} rowKey={(order) => order.display_id} /></Card>
    <Pagination page={page} totalPages={totalPages} onPageChange={setPage} />
    <p className="visually-hidden" aria-live="polite">Showing page {page} of {totalPages}.</p>
  </div>;
}
