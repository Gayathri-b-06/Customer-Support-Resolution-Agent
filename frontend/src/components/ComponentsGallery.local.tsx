import { useState } from "react";
import type { TicketStatus } from "../api/generated";
import { Card } from "./Card";
import { ConfirmDialog } from "./ConfirmDialog";
import { DataTable } from "./DataTable";
import { DateText } from "./DateText";
import { MoneyText } from "./MoneyText";
import { Pagination } from "./Pagination";
import { ShipmentChip } from "./ShipmentChip";
import { StatusChip } from "./StatusChip";
import { TICKET_STATUSES } from "./ticketStatuses";
import { Tabs } from "./Tabs";
import type { TabItem } from "./Tabs";
import { useToast } from "./useToast";

export const COMPONENT_GALLERY_BUILD_MARKER = "P1F4_COMPONENT_GALLERY_MARKER";
const demoTabs: TabItem[] = [
  { id: "first", label: "First tab", count: 2, content: <p>First tab content</p> },
  { id: "second", label: "Second tab", content: <p>Second tab content</p> },
];
const demoRows = [{ id: "ORD102", amount: 249900 }, { id: "ORD103", amount: 12500000 }];

function GalleryContents() {
  const [dialogOpen, setDialogOpen] = useState(false);
  const [page, setPage] = useState(1);
  const { showToast } = useToast();
  return <main className="components-gallery">
    <h1>Shared components gallery</h1>
    <Card title="Ticket status chips"><div className="gallery-row">{TICKET_STATUSES.map((status) => <StatusChip key={status} status={status as TicketStatus} />)}</div></Card>
    <Card title="Shipment chips"><div className="gallery-row"><ShipmentChip status="processing" /><ShipmentChip status="in_transit" /><ShipmentChip status="delivered" /><ShipmentChip status="unknown" /></div></Card>
    <Card title="MoneyText states"><div className="gallery-row"><MoneyText paise={0} /><MoneyText paise={99} decimals /><MoneyText paise={249900} /><MoneyText paise={12500000} /><MoneyText paise={-1} /><MoneyText paise={249900.2} /></div></Card>
    <Card title="DateText states"><div className="gallery-row"><DateText value="2026-10-19T19:00:00Z" /><DateText value="2026-10-19T19:00:00Z" relativeLabel="Yesterday" /><DateText value={undefined} /><DateText value="bad date" /></div></Card>
    <Card title="Tabs"><Tabs tabs={demoTabs} label="Gallery tabs" /></Card>
    <Card title="Responsive data table"><DataTable rows={demoRows} rowKey={(row) => row.id} columns={[
      { key: "id", header: "Order ID", render: (row) => row.id },
      { key: "amount", header: "Amount", render: (row) => <MoneyText paise={row.amount} /> },
    ]} /><Pagination page={page} totalPages={3} onPageChange={setPage} /></Card>
    <Card title="Toast and confirmation"><div className="gallery-row"><button type="button" onClick={() => showToast("Your changes were saved.")}>Show toast</button><button type="button" onClick={() => setDialogOpen(true)}>Open dialog</button></div></Card>
    <Card title="Escaped text"><p>{'<img onerror="alert(1)">'}</p></Card>
    <ConfirmDialog open={dialogOpen} title="Confirm sample action" description="This is a gallery preview only." onConfirm={() => setDialogOpen(false)} onCancel={() => setDialogOpen(false)} />
  </main>;
}

export default function ComponentsGallery() {
  return <GalleryContents />;
}
