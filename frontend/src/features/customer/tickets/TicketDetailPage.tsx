import { useEffect, useRef, useState, type FormEvent } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import type { EvidenceListItem } from "../../../api/generated";
import { ApiError } from "../../../api/client";
import { createEvidenceObjectUrl } from "../../../api/evidenceDownload";
import { useCreateMessage, useDownloadEvidence, useEvidence, useMessages, useOrder, useTicket, useUploadEvidence } from "../../../api/hooks";
import { Button } from "../../../components/Button";
import { Card } from "../../../components/Card";
import { DateText } from "../../../components/DateText";
import { EmptyState } from "../../../components/EmptyState";
import { MoneyText } from "../../../components/MoneyText";
import { ShipmentChip } from "../../../components/ShipmentChip";
import { StatusChip } from "../../../components/StatusChip";
import { Tabs } from "../../../components/Tabs";
import { useToast } from "../../../components/useToast";
import { CustomerError, CustomerNotFound, CustomerSkeleton, FocusableHeading } from "../customerScreenSupport";
import { friendlyError, isNeutralRecordDenial, useDelayedSkeleton } from "../customerScreenUtils";

const MAX_MESSAGE_LENGTH = 4000;

export function TicketDetailPage() {
  const { id: ticketId } = useParams();
  const [searchParams] = useSearchParams();
  const readOnlyHistory = searchParams.get("view") === "history";
  const [selectedTab, setSelectedTab] = useState<string>();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const messageRef = useRef<HTMLTextAreaElement>(null);
  const evidenceListRef = useRef<HTMLDivElement>(null);
  const messageLock = useRef(false);
  const uploadLock = useRef(false);
  const toast = useToast();
  const ticket = useTicket(ticketId ?? "");
  const order = useOrder(ticket.data?.order_id ?? "", ticket.data?.order_id !== undefined);
  const messages = useMessages(ticketId ?? "", { limit: 500, offset: 0 });
  const evidence = useEvidence(ticketId ?? "", { limit: 100, offset: 0 });
  const showSkeleton = useDelayedSkeleton(ticket.isPending || order.isPending || messages.isPending || evidence.isPending);
  const createMessage = useCreateMessage(ticketId ?? "");
  const uploadEvidence = useUploadEvidence(ticketId ?? "");
  const [draft, setDraft] = useState("");
  const [messageError, setMessageError] = useState("");
  const [sentAnnouncement, setSentAnnouncement] = useState("");
  const [uploadError, setUploadError] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);

  useEffect(() => { if (ticket.data) headingRef.current?.focus(); }, [ticket.data]);

  if (showSkeleton) return <CustomerSkeleton label="Loading complaint details" />;
  if (ticket.isError) return isNeutralRecordDenial(ticket.error) ? <CustomerNotFound /> : <CustomerError retry={() => { void ticket.refetch(); }} />;
  if (evidence.isError) return isNeutralRecordDenial(evidence.error) ? <CustomerNotFound /> : <CustomerError retry={() => { void evidence.refetch(); }} />;
  if (!ticket.data || !messages.data || !order.data || !evidence.data) return null;
  if (order.isError) return isNeutralRecordDenial(order.error) ? <CustomerNotFound /> : <CustomerError retry={() => { void order.refetch(); }} />;
  if (messages.isError) return <CustomerError retry={() => { void messages.refetch(); }} />;

  const ticketStatus = ticket.data.status;
  const photoCount = ticket.data.evidence.find((item) => item.kind === "photo")?.count ?? 0;
  const descriptionCount = ticket.data.evidence.find((item) => item.kind === "description")?.count ?? 0;
  const photoRows = evidence.data.items.filter((item) => item.kind === "photo");

  async function sendMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (createMessage.isPending || messageLock.current) return;
    const body = draft.trim();
    if (!body) { setMessageError("Enter a message before sending."); return; }
    if (body.length > MAX_MESSAGE_LENGTH) { setMessageError("Keep your message to 4,000 characters or fewer."); return; }
    setMessageError("");
    messageLock.current = true;
    try {
      await createMessage.mutateAsync({ body });
      setDraft("");
      setSentAnnouncement("Message sent. An agent reply is not available yet.");
      toast.showToast("Message sent.");
      messageRef.current?.focus();
    } catch (error) {
      setMessageError(friendlyError(error, "Your message could not be sent. Try again."));
    } finally {
      messageLock.current = false;
    }
  }

  async function submitPhoto(file: File | undefined) {
    if (!file || uploadEvidence.isPending || uploadLock.current) return;
    setUploadError("");
    if (file.type !== "image/jpeg" && file.type !== "image/png") {
      setUploadError("Choose a JPEG or PNG photo.");
      return;
    }
    uploadLock.current = true;
    try {
      await uploadEvidence.mutateAsync({ file, kind: "photo" });
      toast.showToast("Photo uploaded.");
      evidenceListRef.current?.focus();
    } catch (error) {
      setUploadError(friendlyError(error, "The photo could not be uploaded. Try again."));
    } finally {
      uploadLock.current = false;
    }
  }

  const conversation = messages.data.items.length === 0 ? (
    <EmptyState title="No messages yet" detail="Messages you send are saved here. An agent reply is not available yet." />
  ) : <ol className="customer-message-list">
    {messages.data.items.map((message) => <li className={`customer-message customer-message--${message.sender_role}`} key={message.id}>
      <span>{message.body}</span>
      <span className="customer-message-meta"><DateText value={message.created_at} /> · {message.sender_role}</span>
    </li>)}
  </ol>;
  const tabs = [
    { id: "overview", label: "Overview", content: <OverviewPanel ticket={ticket.data} order={order.data} /> },
    { id: "chat", label: "Chat", count: messages.data.total, content: <section className="customer-page" aria-label="Conversation">
      {conversation}
      {!readOnlyHistory && <p className="customer-field-hint">There is no agent reply in this phase.</p>}
      {!readOnlyHistory && <form className="customer-form" onSubmit={(event) => { void sendMessage(event); }}>
        <div className="customer-field"><label htmlFor="ticket-message">Your message</label><textarea ref={messageRef} id="ticket-message" value={draft} maxLength={MAX_MESSAGE_LENGTH} onChange={(event) => setDraft(event.currentTarget.value)} aria-describedby="ticket-message-count" /></div>
        <p id="ticket-message-count" className="customer-field-hint">{draft.length} / {MAX_MESSAGE_LENGTH} characters</p>
        {messageError && <p role="alert" className="customer-form-error">{messageError}</p>}
        <Button type="submit" disabled={createMessage.isPending}>{createMessage.isPending ? "Sending…" : "Send message"}</Button>
        <p role="status" aria-live="polite" className="visually-hidden">{sentAnnouncement}</p>
      </form>}
    </section> },
    { id: "evidence", label: "Evidence", count: photoCount, content: <section className="customer-page" aria-label="Evidence">
      <Card title="Photos"><p>{photoCount} photo{photoCount === 1 ? "" : "s"} saved on this ticket.</p>
        <div ref={evidenceListRef} tabIndex={-1} aria-label="Saved photos">
          {photoRows.length === 0 ? <EmptyState title="No photos yet" detail="Uploaded photos will appear here." /> : <ul className="customer-photo-list">
            {photoRows.map((item) => <li key={item.id}><EvidencePhoto ticketId={ticketId ?? ""} evidence={item} /></li>)}
          </ul>}
        </div>
      </Card>
      <Card title="Upload a photo"><form className="customer-form" onSubmit={(event) => { event.preventDefault(); void submitPhoto(selectedFile ?? undefined); }}>
        <div className="customer-field"><label htmlFor="photo-evidence">Photo</label><input id="photo-evidence" name="photo" type="file" accept="image/jpeg,image/png" onChange={(event) => { const file = event.currentTarget.files?.[0] ?? null; setSelectedFile(file); setUploadError(file && file.type !== "image/jpeg" && file.type !== "image/png" ? "Choose a JPEG or PNG photo." : ""); }} /></div>
        <p className="customer-field-hint">JPEG or PNG. The active policy’s file-size limit is checked by the server.</p>
        {uploadError && <p className="customer-form-error" role="alert">{uploadError}</p>}
        {uploadEvidence.error instanceof ApiError && uploadEvidence.error.status === 400 && !uploadError && <p className="customer-form-error" role="alert">{uploadEvidence.error.message}</p>}
        {uploadEvidence.isPending && <p role="status" aria-live="polite">Uploading photo…</p>}
        <Button type="submit" disabled={uploadEvidence.isPending}>Upload photo</Button>
      </form></Card>
      {descriptionCount > 0 && <p className="customer-field-hint">A damage description is saved on this ticket.</p>}
    </section> },
    { id: "timeline", label: "Timeline", content: <EmptyState title="Activity will appear here as your request progresses" detail="There are no activity events to show yet." /> },
  ];

  return <div className="customer-page">
    <div className="customer-section-heading"><FocusableHeading headingRef={headingRef}>{ticket.data.display_id} · {CATEGORY_LABELS[ticket.data.category]}</FocusableHeading><StatusChip status={ticketStatus} /></div>
    <Tabs tabs={tabs} label="Ticket details" selectedId={selectedTab ?? (readOnlyHistory ? "chat" : undefined)} onSelect={setSelectedTab} />
  </div>;
}

function EvidencePhoto({ ticketId, evidence }: { ticketId: string; evidence: EvidenceListItem }) {
  const { mutateAsync } = useDownloadEvidence(ticketId, evidence.id);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewError, setPreviewError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    let objectUrl: string | undefined;
    void mutateAsync({ signal: controller.signal }).then((blob) => {
      if (!active) return;
      objectUrl = createEvidenceObjectUrl(blob);
      setPreviewUrl(objectUrl);
    }).catch((error: unknown) => {
      if (active && !controller.signal.aborted) {
        setPreviewError(friendlyError(error, "This photo could not be displayed."));
      }
    });
    return () => {
      active = false;
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [mutateAsync]);

  return <article className="customer-file-info">
    <strong>{evidence.original_name}</strong>
    <span>{evidence.content_type} · {evidence.size_bytes} bytes · <DateText value={evidence.created_at} /></span>
    {previewUrl ? <><img className="customer-evidence-preview" src={previewUrl} alt={`Photo: ${evidence.original_name}`} /><a href={previewUrl} download="evidence-photo">Download photo</a></> : !previewError ? <p role="status">Loading photo preview…</p> : null}
    {previewError && <p role="alert">{previewError}</p>}
  </article>;
}

function OverviewPanel({ ticket, order }: { ticket: NonNullable<ReturnType<typeof useTicket>["data"]>; order: NonNullable<ReturnType<typeof useOrder>["data"]> }) {
  return <div className="customer-grid">
    {ticket.status_text && <Card title="What happens next"><p className="customer-status-note">{ticket.status_text}</p></Card>}
    <Card title="Order details">
      <dl className="customer-detail-list">
        <div><dt>Order ID</dt><dd>{order.display_id}</dd></div>
        <div><dt>Product</dt><dd>{order.items.map((item) => item.product_name).join(", ")}</dd></div>
        <div><dt>Shipment</dt><dd><ShipmentChip status={order.shipment_status} /></dd></div>
        <div><dt>Paid amount</dt><dd><MoneyText paise={order.paid_amount_minor} /></dd></div>
        <div><dt>Delivered</dt><dd><DateText value={order.delivered_at} /></dd></div>
        <div><dt>Estimated delivery</dt><dd><DateText value={order.estimated_delivery} /></dd></div>
      </dl>
    </Card>
    <Card title="Ticket dates"><dl className="customer-detail-list"><div><dt>Created</dt><dd><DateText value={ticket.created_at} /></dd></div><div><dt>Updated</dt><dd><DateText value={ticket.updated_at} /></dd></div></dl></Card>
  </div>;
}

const CATEGORY_LABELS: Record<NonNullable<ReturnType<typeof useTicket>["data"]>["category"], string> = {
  order_status: "Order status",
  refund_request: "Refund request",
  damaged_item: "Damaged item",
};
