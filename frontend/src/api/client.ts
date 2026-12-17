import type {
  AuthUserResponse,
  ApprovalReviewResponse,
  CreateMessageData,
  CreateReviewerNoteData,
  DecideApprovalData,
  CreateTicketData,
  DownloadEvidenceData,
  ErrorResponse,
  EvidenceListResponse,
  GetOrderData,
  GetPolicyData,
  GetApprovalData,
  GetEscalationReviewData,
  GetRunData,
  GetTicketData,
  HealthResponse2,
  ListApprovalsData,
  ListEvidenceData,
  ListMessagesData,
  ListOrdersData,
  ListRunEventsData,
  ListTicketsData,
  ListPoliciesResponse,
  ListReviewerTicketsData,
  LoginData,
  MessageListResponse,
  MessageResponse,
  OrderListResponse,
  OrderResponse,
  PolicyDocumentDetail,
  ReviewerDecisionResponse,
  ReviewerNoteCreateResponse,
  TicketCreateResponse,
  TicketDetailResponse,
  TicketListResponse,
  UploadEvidenceData,
  ReviewerQueueResponse,
  ReviewerTicketListResponse,
  RunEventsResponse,
  RunStatusResponse,
} from "./generated";

type RequestOptions = {
  signal?: AbortSignal;
};

export type FormFieldErrors = Readonly<Record<string, readonly string[]>>;

export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly fieldErrors: FormFieldErrors | undefined;

  constructor(code: string, message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    // The current API error schema has no field details, so forms receive none.
    this.fieldErrors = undefined;
  }
}

function isStructuredError(value: unknown): value is ErrorResponse {
  if (typeof value !== "object" || value === null || !("error" in value)) {
    return false;
  }
  const error = value.error;
  return (
    typeof error === "object" &&
    error !== null &&
    "code" in error &&
    typeof error.code === "string" &&
    "message" in error &&
    typeof error.message === "string"
  );
}

async function requestJson<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      ...init,
      credentials: "same-origin",
    });
  } catch (error) {
    if (init.signal?.aborted) {
      throw error;
    }
    throw new ApiError("NETWORK_ERROR", "The network request failed.", 0);
  }

  if (!response.ok) {
    const contentType = response.headers.get("content-type") ?? "";
    let body: unknown;
    if (contentType.includes("application/json")) {
      try {
        body = await response.json();
      } catch {
        body = undefined;
      }
    }
    if (isStructuredError(body)) {
      throw new ApiError(
        body.error.code,
        body.error.message,
        response.status,
      );
    }
    if (response.status === 502 || response.status === 503 || response.status === 504) {
      throw new ApiError(
        "SERVICE_UNAVAILABLE",
        "The service is temporarily unavailable.",
        response.status,
      );
    }
    throw new ApiError("HTTP_ERROR", "The request could not be completed.", response.status);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

function apiErrorFromResponse(status: number, contentType: string, responseText: string): ApiError {
  let body: unknown;
  if (contentType.includes("application/json")) {
    try { body = JSON.parse(responseText) as unknown; } catch { body = undefined; }
  }
  if (isStructuredError(body)) return new ApiError(body.error.code, body.error.message, status);
  if (status === 502 || status === 503 || status === 504) {
    return new ApiError("SERVICE_UNAVAILABLE", "The service is temporarily unavailable.", status);
  }
  return new ApiError("HTTP_ERROR", "The request could not be completed.", status);
}

type QueryValue = string | number | readonly string[] | null | undefined;

function queryString(query: Record<string, QueryValue>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (Array.isArray(value)) {
      for (const item of value) params.append(key, item);
    } else if (value !== undefined && value !== null) {
      params.set(key, String(value));
    }
  }
  const encoded = params.toString();
  return encoded === "" ? "" : `?${encoded}`;
}

export function login(body: LoginData["body"]): Promise<AuthUserResponse> {
  return requestJson("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function logout(): Promise<void> {
  return requestJson("/auth/logout", { method: "POST" });
}

export function me(options: RequestOptions = {}): Promise<AuthUserResponse> {
  return requestJson("/auth/me", { signal: options.signal });
}

export function getHealth(options: RequestOptions = {}): Promise<HealthResponse2> {
  return requestJson("/health", { signal: options.signal });
}

export function listOrders(
  query: NonNullable<ListOrdersData["query"]> = {},
  options: RequestOptions = {},
): Promise<OrderListResponse> {
  return requestJson(`/orders${queryString(query)}`, { signal: options.signal });
}

export function getOrder(
  orderId: GetOrderData["path"]["order_id"],
  options: RequestOptions = {},
): Promise<OrderResponse> {
  return requestJson(`/orders/${encodeURIComponent(orderId)}`, {
    signal: options.signal,
  });
}

export function listTickets(
  query: NonNullable<ListTicketsData["query"]> = {},
  options: RequestOptions = {},
): Promise<TicketListResponse> {
  return requestJson(`/tickets${queryString(query)}`, { signal: options.signal });
}

type ReviewerQueueListQuery = Omit<
  NonNullable<ListApprovalsData["query"]>,
  "tab"
> & { tab: ReviewerQueueResponse["tab"] };

export function listApprovals(
  query: ReviewerQueueListQuery,
  options: RequestOptions = {},
): Promise<ReviewerQueueResponse> {
  return requestJson(`/approvals${queryString(query)}`, {
    signal: options.signal,
  });
}

type ReviewerTicketsQuery = NonNullable<ListReviewerTicketsData["query"]>;

export function listReviewerTickets(
  query: ReviewerTicketsQuery,
  options: RequestOptions = {},
): Promise<ReviewerTicketListResponse> {
  return requestJson(`/reviewer/tickets${queryString(query)}`, {
    signal: options.signal,
  });
}

export function listPolicies(options: RequestOptions = {}): Promise<ListPoliciesResponse> {
  return requestJson("/policies", { signal: options.signal });
}

export function getPolicy(
  documentKey: GetPolicyData["path"]["document_key"],
  version: GetPolicyData["path"]["version"],
  options: RequestOptions = {},
): Promise<PolicyDocumentDetail> {
  return requestJson(
    `/policies/${encodeURIComponent(documentKey)}/${encodeURIComponent(version)}`,
    { signal: options.signal },
  );
}

export function getApproval(
  approvalId: GetApprovalData["path"]["approval_id"],
  options: RequestOptions = {},
): Promise<ApprovalReviewResponse> {
  return requestJson(`/approvals/${encodeURIComponent(approvalId)}`, {
    signal: options.signal,
  });
}

export function getEscalation(
  ticketId: GetEscalationReviewData["path"]["ticket_id"],
  options: RequestOptions = {},
): Promise<import("./generated").EscalationReviewResponse> {
  return requestJson(`/tickets/${encodeURIComponent(ticketId)}/review`, {
    signal: options.signal,
  });
}

export function decideApproval(
  approvalId: DecideApprovalData["path"]["approval_id"],
  body: DecideApprovalData["body"],
): Promise<ReviewerDecisionResponse> {
  return requestJson(`/approvals/${encodeURIComponent(approvalId)}/decision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function createReviewerNote(
  ticketId: CreateReviewerNoteData["path"]["ticket_id"],
  body: CreateReviewerNoteData["body"],
): Promise<ReviewerNoteCreateResponse> {
  return requestJson(`/tickets/${encodeURIComponent(ticketId)}/notes`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function createTicket(body: CreateTicketData["body"]): Promise<TicketCreateResponse> {
  return requestJson("/tickets", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function getTicket(
  ticketId: GetTicketData["path"]["ticket_id"],
  options: RequestOptions = {},
): Promise<TicketDetailResponse> {
  return requestJson(`/tickets/${encodeURIComponent(ticketId)}`, {
    signal: options.signal,
  });
}

export function getRun(
  runId: GetRunData["path"]["run_id"],
  options: RequestOptions = {},
): Promise<RunStatusResponse> {
  return requestJson(`/runs/${encodeURIComponent(runId)}`, {
    signal: options.signal,
  });
}

export function listRunEvents(
  runId: ListRunEventsData["path"]["run_id"],
  query: NonNullable<ListRunEventsData["query"]> = {},
  options: RequestOptions = {},
): Promise<RunEventsResponse> {
  return requestJson(
    `/runs/${encodeURIComponent(runId)}/events${queryString(query)}`,
    { signal: options.signal },
  );
}

export function listMessages(
  ticketId: ListMessagesData["path"]["ticket_id"],
  query: NonNullable<ListMessagesData["query"]> = {},
  options: RequestOptions = {},
): Promise<MessageListResponse> {
  return requestJson(
    `/tickets/${encodeURIComponent(ticketId)}/messages${queryString(query)}`,
    { signal: options.signal },
  );
}

export function listEvidence(
  ticketId: ListEvidenceData["path"]["ticket_id"],
  query: NonNullable<ListEvidenceData["query"]> = {},
  options: RequestOptions = {},
): Promise<EvidenceListResponse> {
  return requestJson(
    `/tickets/${encodeURIComponent(ticketId)}/evidence${queryString(query)}`,
    { signal: options.signal },
  );
}

export function createMessage(
  ticketId: CreateMessageData["path"]["ticket_id"],
  body: CreateMessageData["body"],
): Promise<MessageResponse> {
  return requestJson(`/tickets/${encodeURIComponent(ticketId)}/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function uploadEvidence(
  ticketId: UploadEvidenceData["path"]["ticket_id"],
  body: UploadEvidenceData["body"],
  options: { onProgress?: (percent: number) => void } = {},
): Promise<import("./generated").EvidenceResponse> {
  const form = new FormData();
  form.append("file", body.file);
  if (body.kind !== undefined) form.append("kind", body.kind);
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", `/api/tickets/${encodeURIComponent(ticketId)}/evidence`);
    request.withCredentials = true;
    request.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        options.onProgress?.(Math.min(100, Math.round((event.loaded / event.total) * 100)));
      }
    };
    request.onerror = () => reject(new ApiError("NETWORK_ERROR", "The network request failed.", 0));
    request.onload = () => {
      if (request.status < 200 || request.status >= 300) {
        reject(apiErrorFromResponse(request.status, request.getResponseHeader("content-type") ?? "", request.responseText));
        return;
      }
      try {
        resolve(JSON.parse(request.responseText) as import("./generated").EvidenceResponse);
      } catch {
        reject(new ApiError("INVALID_RESPONSE", "The service returned an invalid response.", request.status));
      }
    };
    request.send(form);
  });
}

export async function downloadEvidence(
  data: DownloadEvidenceData["path"],
  options: RequestOptions = {},
): Promise<Blob> {
  let response: Response;
  try {
    response = await fetch(
      `/api/tickets/${encodeURIComponent(data.ticket_id)}/evidence/${encodeURIComponent(data.evidence_id)}`,
      { credentials: "same-origin", signal: options.signal },
    );
  } catch (error) {
    if (options.signal?.aborted) throw error;
    throw new ApiError("NETWORK_ERROR", "The network request failed.", 0);
  }
  if (!response.ok) {
    const contentType = response.headers.get("content-type") ?? "";
    let body: unknown;
    if (contentType.includes("application/json")) {
      try {
        body = await response.json();
      } catch {
        body = undefined;
      }
    }
    if (isStructuredError(body)) {
      throw new ApiError(body.error.code, body.error.message, response.status);
    }
    if (response.status === 502 || response.status === 503 || response.status === 504) {
      throw new ApiError("SERVICE_UNAVAILABLE", "The service is temporarily unavailable.", response.status);
    }
    throw new ApiError("HTTP_ERROR", "The request could not be completed.", response.status);
  }
  return response.blob();
}
