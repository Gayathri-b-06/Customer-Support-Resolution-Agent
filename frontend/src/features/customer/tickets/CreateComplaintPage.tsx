import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import type { ComplaintCategory } from "../../../api/generated";
import { ApiError } from "../../../api/client";
import { useCreateTicket, useOrders } from "../../../api/hooks";
import { Button } from "../../../components/Button";
import { Card } from "../../../components/Card";
import { EmptyState } from "../../../components/EmptyState";
import { useToast } from "../../../components/useToast";
import { CustomerError, CustomerSkeleton, FocusableHeading } from "../customerScreenSupport";
import { friendlyError, useDelayedSkeleton } from "../customerScreenUtils";

const MAX_MESSAGE_LENGTH = 4000;
const CATEGORIES: readonly { id: ComplaintCategory; label: string; hint: string }[] = [
  { id: "order_status", label: "Order status", hint: "Where is my order?" },
  { id: "refund_request", label: "Refund request", hint: "I want a refund." },
  { id: "damaged_item", label: "Damaged item", hint: "My item is damaged." },
];

export function CreateComplaintPage() {
  const navigate = useNavigate();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const submitLock = useRef(false);
  const toast = useToast();
  const orders = useOrders({ limit: 100, offset: 0 });
  const createTicket = useCreateTicket();
  const [category, setCategory] = useState<ComplaintCategory>("order_status");
  const [orderId, setOrderId] = useState("");
  const [message, setMessage] = useState("");
  const [validationError, setValidationError] = useState("");
  const [validationErrorField, setValidationErrorField] = useState<"order" | "message">("message");
  const showSkeleton = useDelayedSkeleton(orders.isPending);
  useEffect(() => { headingRef.current?.focus(); }, []);

  if (showSkeleton) return <CustomerSkeleton label="Loading your orders" />;
  if (orders.isError) return <CustomerError retry={() => { void orders.refetch(); }} />;
  if (!orders.data) return null;
  if (orders.data.total === 0) return <EmptyState title="No orders available" detail="An order is needed before you can create a complaint." />;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (createTicket.isPending || submitLock.current) return;
    const trimmed = message.trim();
    if (!orderId) { setValidationErrorField("order"); setValidationError("Choose an order."); return; }
    if (!trimmed) { setValidationErrorField("message"); setValidationError("Enter a message before continuing."); return; }
    if (trimmed.length > MAX_MESSAGE_LENGTH) { setValidationErrorField("message"); setValidationError("Keep your message to 4,000 characters or fewer."); return; }
    setValidationError("");
    submitLock.current = true;
    try {
      const created = await createTicket.mutateAsync({ category, order_id: orderId, message: trimmed });
      toast.showToast("Complaint created.");
      navigate(`/complaints/${encodeURIComponent(created.display_id)}`);
    } catch (error) {
      setValidationErrorField("message");
      setValidationError(friendlyError(error, "Your complaint could not be created. Try again."));
    } finally {
      submitLock.current = false;
    }
  }

  const serverError = createTicket.error instanceof ApiError ? createTicket.error.message : undefined;
  return <div className="customer-page">
    <FocusableHeading headingRef={headingRef}>Start a new complaint</FocusableHeading>
    <p className="customer-page-subtitle">Choose a topic and tell us what happened.</p>
    {/* I collect the initial category, order and message before opening the saved ticket conversation. */}
    <Card>
      <form className="customer-form" onSubmit={(event) => { void submit(event); }}>
        <fieldset>
          <legend>What do you need help with?</legend>
          <div className="customer-choice-grid">
            {CATEGORIES.map((item) => <button key={item.id} type="button" className="customer-choice" aria-pressed={category === item.id} onClick={() => setCategory(item.id)}>
              <strong>{item.label}</strong><span>{item.hint}</span>
            </button>)}
          </div>
        </fieldset>
        <div className="customer-field">
          <label htmlFor="complaint-order">Order</label>
          <select id="complaint-order" value={orderId} onChange={(event) => setOrderId(event.currentTarget.value)} aria-describedby={validationError && validationErrorField === "order" ? "complaint-form-error" : undefined} required>
            <option value="">Choose an order</option>
            {orders.data.items.map((order) => <option key={order.display_id} value={order.display_id}>{order.display_id} · {order.items.map((item) => item.product_name).join(", ")}</option>)}
          </select>
        </div>
        <div className="customer-field">
          <label htmlFor="complaint-message">Message</label>
          <textarea id="complaint-message" value={message} maxLength={MAX_MESSAGE_LENGTH} onChange={(event) => setMessage(event.currentTarget.value)} aria-describedby={validationError && validationErrorField === "message" ? "complaint-message-count complaint-form-error" : "complaint-message-count"} required />
          <p id="complaint-message-count" className="customer-field-hint">{message.length} / {MAX_MESSAGE_LENGTH} characters. The server checks the final message.</p>
        </div>
        {(validationError || serverError) && <p id="complaint-form-error" className="customer-form-error" role="alert">{validationError || serverError}</p>}
        <Button type="submit" disabled={createTicket.isPending}>{createTicket.isPending ? "Sending…" : "Send complaint"}</Button>
        <p className="visually-hidden" role="status" aria-live="polite">{createTicket.isSuccess ? "Complaint created." : ""}</p>
      </form>
    </Card>
  </div>;
}
