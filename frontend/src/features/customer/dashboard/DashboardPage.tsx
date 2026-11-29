import { useEffect, useRef } from "react";
import { MessageCircle } from "lucide-react";
import { Link } from "react-router-dom";
import type { DataColumn } from "../../../components/DataTable";
import { Card } from "../../../components/Card";
import { DataTable } from "../../../components/DataTable";
import { DateText } from "../../../components/DateText";
import { EmptyState } from "../../../components/EmptyState";
import { ShipmentChip } from "../../../components/ShipmentChip";
import { StatusChip } from "../../../components/StatusChip";
import { useMe, useOrders, useTickets } from "../../../api/hooks";
import { CustomerError, CustomerSkeleton, FocusableHeading } from "../customerScreenSupport";
import { useDelayedSkeleton } from "../customerScreenUtils";
import { TICKET_STATUS_GROUPS } from "../tickets/statusGroups";

export function DashboardPage() {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const user = useMe();
  const orders = useOrders({ limit: 5, offset: 0 });
  const recentTickets = useTickets({ limit: 3, offset: 0 });
  const openCount = useTickets({ status: [...TICKET_STATUS_GROUPS.open], limit: 1, offset: 0 });
  const resolvedCount = useTickets({ status: [...TICKET_STATUS_GROUPS.resolved], limit: 1, offset: 0 });
  const queries = [user, orders, recentTickets, openCount, resolvedCount];
  const showSkeleton = useDelayedSkeleton(queries.some((query) => query.isPending));
  const errorQuery = queries.find((query) => query.isError);

  useEffect(() => { headingRef.current?.focus(); }, []);

  if (showSkeleton) return <CustomerSkeleton label="Loading dashboard" />;
  if (errorQuery) return <CustomerError retry={() => { for (const query of queries) void query.refetch(); }} />;
  if (!user.data || !orders.data || !recentTickets.data || !openCount.data || !resolvedCount.data) return null;

  const firstName = user.data.display_name.trim().split(/\s+/u)[0] ?? user.data.display_name;
  const orderColumns: readonly DataColumn<(typeof orders.data.items)[number]>[] = [
    { key: "order", header: "Order ID", render: (order) => <Link className="customer-row-link" to={`/orders/${encodeURIComponent(order.display_id)}`}>{order.display_id}</Link> },
    { key: "product", header: "Product", render: (order) => order.items.map((item) => item.product_name).join(", ") },
    { key: "shipment", header: "Shipment", render: (order) => <ShipmentChip status={order.shipment_status} /> },
    { key: "date", header: "Delivery date", render: (order) => <DateText value={order.delivered_at ?? order.estimated_delivery} /> },
    { key: "view", header: "Action", render: (order) => <Link to={`/orders/${encodeURIComponent(order.display_id)}`}>View</Link> },
  ];

  return <div className="customer-page">
    <FocusableHeading headingRef={headingRef}>Hello, {firstName}!</FocusableHeading>
    <p className="customer-page-subtitle">Here’s an overview of your orders and support requests.</p>
    <div className="customer-grid customer-stats" aria-label="Account summary">
      <Card><div className="customer-stat"><span className="customer-stat-label">Total orders</span><span className="customer-stat-value">{orders.data.total}</span></div></Card>
      <Card><div className="customer-stat"><span className="customer-stat-label customer-stat-label--with-icon"><MessageCircle aria-hidden="true" className="customer-stat-icon-neutral" />Open complaints</span><span className="customer-stat-value">{openCount.data.total}</span></div></Card>
      <Card><div className="customer-stat"><span className="customer-stat-label">Resolved</span><span className="customer-stat-value">{resolvedCount.data.total}</span></div></Card>
    </div>
    <Card>
      <div className="customer-section-heading"><h2>Recent orders</h2><Link to="/orders">View all</Link></div>
      {orders.data.items.length === 0 ? <EmptyState title="No orders yet" detail="Your orders will appear here." /> : <DataTable columns={orderColumns} rows={orders.data.items} rowKey={(order) => order.display_id} />}
    </Card>
    <Card>
      <div className="customer-section-heading"><h2>Your complaints</h2><Link to="/complaints">View all</Link></div>
      {recentTickets.data.items.length === 0 ? <EmptyState title="No complaints yet" detail="Your support requests will appear here." /> : <ul className="customer-inline-list">
        {recentTickets.data.items.map((ticket) => <li key={ticket.display_id}>
          <span><Link className="customer-row-link" to={`/complaints/${encodeURIComponent(ticket.display_id)}`}>{ticket.display_id}</Link> · {ticket.summary ?? ""}</span>
          <StatusChip status={ticket.status} />
        </li>)}
      </ul>}
    </Card>
    <p className="visually-hidden" aria-live="polite">Dashboard loaded.</p>
  </div>;
}
