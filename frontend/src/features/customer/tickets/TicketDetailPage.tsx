import { useEffect, useRef, useState, type FormEvent } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { ApiError } from "../../../api/client";
import { ticketPollingInterval, useCreateMessage, useDocumentVisible, useDownloadEvidence, useEvidence, useMessages, useOrder, useRun, useRunEvents, useTicket, useTicketStatusTransition, useUploadEvidence } from "../../../api/hooks";
import { Button } from "../../../components/Button";
import { Card } from "../../../components/Card";
import { ChatBubble } from "../../../components/ChatBubble";
import { ChatCard } from "../../../components/ChatCard";
import { DateText } from "../../../components/DateText";
import { EvidenceGrid } from "../../../components/EvidenceGrid";
import { EmptyState } from "../../../components/EmptyState";
import { MoneyText } from "../../../components/MoneyText";
import { ShipmentChip } from "../../../components/ShipmentChip";
import { StatusChip } from "../../../components/StatusChip";
import { Stepper } from "../../../components/Stepper";
import { Tabs } from "../../../components/Tabs";
import { Timeline } from "../../../components/Timeline";
import { useToast } from "../../../components/useToast";
import { CustomerError, CustomerNotFound, CustomerSkeleton, FocusableHeading } from "../customerScreenSupport";
import { friendlyError, isNeutralRecordDenial, useDelayedSkeleton } from "../customerScreenUtils";
import { RefundResolution } from "./RefundResolution";
import { getSavedRefundConfirmation, latestNotEligibleStatusText } from "./refundResolutionData";

const MAX_MESSAGE_LENGTH = 4000;

export function TicketDetailPage() {
  const { id: ticketId } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const [readOnlyHistory] = useState(() => searchParams.get("view") === "history");
  const requestedTab = searchParams.get("view");
  const activeTab = requestedTab === "overview" || requestedTab === "chat" || requestedTab === "evidence" || requestedTab === "timeline"
    ? requestedTab
    : readOnlyHistory ? "chat" : "overview";
  const headingRef = useRef<HTMLHeadingElement>(null);
  const messageRef = useRef<HTMLTextAreaElement>(null);
  const evidenceListRef = useRef<HTMLDivElement>(null);
  const photoInputRef = useRef<HTMLInputElement>(null);
  const messageLock = useRef(false);
  const uploadLock = useRef(false);
  const toast = useToast();
  const ticket = useTicket(ticketId ?? "");
  const runId = ticket.data?.run_id ?? "";
  const run = useRun(runId, runId.length > 0);
  const runEvents = useRunEvents(runId, run.data?.status, { limit: 100, offset: 0 }, runId.length > 0);
  const ticketTransition = useTicketStatusTransition(ticketId ?? "", ticket.data?.status, ticket.data?.status_text);
  const documentVisible = useDocumentVisible();
  const [animatedEventId, setAnimatedEventId] = useState<string>();
  const lastTimelinePulse = useRef(0);
  const order = useOrder(ticket.data?.order_id ?? "", ticket.data?.order_id !== undefined);
  const messages = useMessages(ticketId ?? "", { limit: 500, offset: 0 });
  const evidence = useEvidence(ticketId ?? "", { limit: 100, offset: 0 });
  const showSkeleton = useDelayedSkeleton(ticket.isPending || order.isPending || messages.isPending || evidence.isPending);
  const showActivitySkeleton = useDelayedSkeleton(runId.length > 0 && (run.isPending || runEvents.isPending));
  const createMessage = useCreateMessage(ticketId ?? "");
  const uploadEvidence = useUploadEvidence(ticketId ?? "");
  const evidenceDownload = useDownloadEvidence(ticketId ?? "");
  const [draft, setDraft] = useState("");
  const [messageError, setMessageError] = useState("");
  const [sentAnnouncement, setSentAnnouncement] = useState("");
  const [uploadError, setUploadError] = useState("");
  const [uploadSizeWarning, setUploadSizeWarning] = useState("");
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadPending, setUploadPending] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploadedThumbnail, setUploadedThumbnail] = useState<{ evidenceId: string; fileName: string; url: string } | null>(null);

  useEffect(() => { if (ticket.data) headingRef.current?.focus(); }, [ticket.data]);
  useEffect(() => {
    const url = uploadedThumbnail?.url;
    return () => { if (url) URL.revokeObjectURL(url); };
  }, [uploadedThumbnail]);
  useEffect(() => {
    if (activeTab !== "timeline") setAnimatedEventId(undefined);
  }, [activeTab]);
  useEffect(() => {
    const trigger = ticketTransition.animationTrigger;
    if (trigger <= lastTimelinePulse.current) return;
    if (!ticket.data || activeTab !== "timeline" || !documentVisible || ticketPollingInterval(ticket.data.status, true) === false) {
      lastTimelinePulse.current = trigger;
      return;
    }
    const newestEventId = runEvents.data?.items.at(-1)?.id;
    if (!newestEventId) return;
    lastTimelinePulse.current = trigger;
    setAnimatedEventId(newestEventId);
  }, [activeTab, documentVisible, runEvents.data, ticket.data, ticketTransition.animationTrigger]);

  if (showSkeleton) return <CustomerSkeleton label="Loading complaint details" />;
  if (ticket.isError) return isNeutralRecordDenial(ticket.error) ? <CustomerNotFound /> : <CustomerError retry={() => { void ticket.refetch(); }} />;
  if (evidence.isError) return isNeutralRecordDenial(evidence.error) ? <CustomerNotFound /> : <CustomerError retry={() => { void evidence.refetch(); }} />;
  if (!ticket.data || !messages.data || !order.data || !evidence.data) return null;
  if (order.isError) return isNeutralRecordDenial(order.error) ? <CustomerNotFound /> : <CustomerError retry={() => { void order.refetch(); }} />;
  if (messages.isError) return <CustomerError retry={() => { void messages.refetch(); }} />;

  const ticketStatus = ticket.data.status;
  const notEligibleStatusText = ticketStatus === "not_eligible"
    ? latestNotEligibleStatusText(messages.data.items)
    : undefined;
  const statusText = notEligibleStatusText ?? ticket.data.status_text;
  const photoCount = ticket.data.evidence.find((item) => item.kind === "photo")?.count ?? 0;
  const descriptionCount = ticket.data.evidence.find((item) => item.kind === "description")?.count ?? 0;
  const photoRows = evidence.data.items.filter((item) => item.kind === "photo");

  function selectTab(tabId: string) {
    setSearchParams((previous) => {
      const next = new URLSearchParams(previous);
      next.set("view", tabId);
      return next;
    }, { replace: true });
  }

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
    if (!file || uploadEvidence.isPending || uploadPending || uploadLock.current) return;
    setUploadError("");
    if (file.type !== "image/jpeg" && file.type !== "image/png") {
      setUploadError("Choose a JPEG or PNG photo.");
      return;
    }
    uploadLock.current = true;
    setUploadPending(true);
    setUploadProgress(0);
    try {
      const savedEvidence = await uploadEvidence.mutateAsync({ file, kind: "photo", onProgress: setUploadProgress });
      setUploadedThumbnail({ evidenceId: savedEvidence.id, fileName: file.name, url: URL.createObjectURL(file) });
      setUploadProgress(100);
      setSelectedFile(null);
      setUploadSizeWarning("");
      if (photoInputRef.current) photoInputRef.current.value = "";
      toast.showToast("Photo uploaded.");
      evidenceListRef.current?.focus();
    } catch (error) {
      setUploadProgress(0);
      setUploadError(uploadFriendlyError(error));
    } finally {
      uploadLock.current = false;
      setUploadPending(false);
      setUploadProgress(0);
    }
  }

  const conversation = messages.data.items.length === 0 ? (
    <EmptyState title="No messages yet" detail="Messages you send are saved here. An agent reply is not available yet." />
  ) : <ol className="customer-message-list">
    {messages.data.items.map((message) => <li className="customer-message-entry" key={message.id}>
      <ChatBubble message={message} />
      {message.card_type !== null && message.card_payload !== null && <ChatCard cardType={message.card_type} payload={message.card_payload} />}
    </li>)}
  </ol>;
  const hasUploadRequest = messages.data.items.some((message) => message.card_type === "upload_request" && message.card_payload !== null);
  const photoUploadForm = <Card title="Upload a photo"><form className="customer-form" onSubmit={(event) => { event.preventDefault(); void submitPhoto(selectedFile ?? undefined); }}>
    <div className="customer-field"><label htmlFor="photo-evidence">Photo</label><input ref={photoInputRef} className="field-input" id="photo-evidence" name="photo" type="file" accept="image/jpeg,image/png" disabled={uploadEvidence.isPending || uploadPending} onChange={(event) => { const file = event.currentTarget.files?.[0] ?? null; setSelectedFile(file); setUploadError(file && file.type !== "image/jpeg" && file.type !== "image/png" ? "Choose a JPEG or PNG photo." : ""); setUploadSizeWarning(file && file.size > ADVISORY_MAX_PHOTO_BYTES ? "This photo is over the 5 MB guide. The server applies the active upload limit." : ""); }} /></div>
    <p className="customer-field-hint">JPEG or PNG. The 5 MB browser check is advisory; the server applies the active upload limit.</p>
    {uploadSizeWarning && <p role="status" className="customer-field-hint">{uploadSizeWarning}</p>}
    {uploadError && <p className="customer-form-error" role="alert">{uploadError}</p>}
    {(uploadEvidence.isPending || uploadProgress > 0) && <div role="status" aria-live="polite"><label htmlFor="photo-upload-progress">Uploading photo</label><progress id="photo-upload-progress" max={100} value={uploadProgress} /> <span>{uploadProgress}%</span></div>}
    <Button className="photo-upload-button" type="submit" disabled={uploadEvidence.isPending || uploadPending || selectedFile === null}>Upload photo</Button>
  </form></Card>;
  const tabs = [
    { id: "overview", label: "Overview", content: <OverviewPanel ticket={ticket.data} order={order.data} statusText={statusText} messages={messages.data.items} /> },
    { id: "chat", label: "Chat", count: messages.data.total, content: <section className="customer-page" aria-label="Conversation">
      {conversation}
      {hasUploadRequest && photoUploadForm}
      {!readOnlyHistory && <p className="customer-field-hint">There is no agent reply in this phase.</p>}
      {!readOnlyHistory && <form className="customer-form" onSubmit={(event) => { void sendMessage(event); }}>
        <div className="customer-field"><label htmlFor="ticket-message">Your message</label><textarea ref={messageRef} id="ticket-message" value={draft} maxLength={MAX_MESSAGE_LENGTH} onChange={(event) => setDraft(event.currentTarget.value)} aria-describedby={messageError ? "ticket-message-count ticket-message-error" : "ticket-message-count"} /></div>
        <p id="ticket-message-count" className="customer-field-hint">{draft.length} / {MAX_MESSAGE_LENGTH} characters</p>
        {messageError && <p id="ticket-message-error" role="alert" className="customer-form-error">{messageError}</p>}
        <Button type="submit" disabled={createMessage.isPending}>{createMessage.isPending ? "Sending…" : "Send message"}</Button>
        <p role="status" aria-live="polite" className="visually-hidden">{sentAnnouncement}</p>
      </form>}
    </section> },
    { id: "evidence", label: "Evidence", count: photoCount, content: <section className="customer-page" aria-label="Evidence">
      <Card title="Photos"><p>{photoCount} photo{photoCount === 1 ? "" : "s"} saved on this ticket.</p>
        <div ref={evidenceListRef} tabIndex={-1} aria-label="Saved photos">
          {photoRows.length === 0 ? <EmptyState title="No photos yet" detail="Uploaded photos will appear here." /> : <EvidenceGrid items={photoRows} ticketId={ticketId ?? ""} onDownload={(item) => evidenceDownload.mutateAsync(item.id)} newlyUploaded={uploadedThumbnail} />}
        </div>
      </Card>
      {photoUploadForm}
      {descriptionCount > 0 && <p className="customer-field-hint">A damage description is saved on this ticket.</p>}
    </section> },
    { id: "timeline", label: "Timeline", content: <section className="customer-page" aria-label="Ticket activity">
      {!runId ? <EmptyState title="Activity will appear here as your request progresses" detail="There are no activity events to show yet." />
        : isNeutralRecordDenial(run.error) || isNeutralRecordDenial(runEvents.error)
          ? <EmptyState title="We couldn’t find that." detail="This activity may not exist or may not be available to your account." />
          : run.isError || runEvents.isError
            ? <CustomerError retry={() => { void run.refetch(); void runEvents.refetch(); }} />
            : showActivitySkeleton
              ? <CustomerSkeleton label="Loading ticket activity" />
              : runEvents.data
                ? runEvents.data.items.length === 0
                  ? <EmptyState title="Activity will appear here as your request progresses" detail="There are no activity events to show yet." />
                  : <Timeline
                    events={runEvents.data.items}
                    animateEventId={animatedEventId}
                    activeRing={activeTab === "timeline" && documentVisible && !showActivitySkeleton && ticketPollingInterval(ticketStatus, true) !== false}
                  />
                : <EmptyState title="Activity will appear here as your request progresses" detail="There are no activity events to show yet." />}
    </section> },
  ];

  return <div className="customer-page">
    <div className="customer-section-heading"><FocusableHeading headingRef={headingRef}>{ticket.data.display_id} · {CATEGORY_LABELS[ticket.data.category]}</FocusableHeading>
      <span className="ticket-status-indicator"><StatusChip status={ticketStatus} animationTrigger={ticketTransition.animationTrigger} /><span className="visually-hidden" aria-live="polite" aria-atomic="true">{ticketTransition.announcement}</span></span>
    </div>
    <Tabs tabs={tabs} label="Ticket details" selectedId={activeTab} onSelect={selectTab} />
  </div>;
}

function OverviewPanel({ ticket, order, statusText, messages }: {
  ticket: NonNullable<ReturnType<typeof useTicket>["data"]>;
  order: NonNullable<ReturnType<typeof useOrder>["data"]>;
  statusText: string | null;
  messages: NonNullable<ReturnType<typeof useMessages>["data"]>["items"];
}) {
  const hasRefundConfirmation = getSavedRefundConfirmation(ticket, messages) !== undefined;
  return <div className="customer-grid">
    <RefundResolution ticket={ticket} messages={messages} />
    <Stepper status={ticket.status} statusText={statusText} />
    {statusText && !hasRefundConfirmation && <Card title="What happens next"><p className="customer-status-note">{statusText}</p></Card>}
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

const ADVISORY_MAX_PHOTO_BYTES = 5 * 1024 * 1024;

function uploadFriendlyError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "INVALID_EVIDENCE") return "This photo did not meet the upload requirements. Choose a JPEG or PNG and check the size guidance.";
    if (error.code === "EVIDENCE_UNAVAILABLE") return "Photo upload is temporarily unavailable. Try again later.";
    if (error.status === 400 || error.status === 413 || error.status === 422) return "The server could not accept this photo. Check its format and size guidance.";
    return "The photo could not be uploaded. Try again.";
  }
  return "The photo could not be uploaded. Try again.";
}
