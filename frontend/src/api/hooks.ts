import {
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import {
  createMessage,
  createReviewerNote,
  createTicket,
  decideApproval,
  downloadEvidence,
  getHealth,
  getApproval,
  getEscalation,
  getOrder,
  getPolicy,
  getRun,
  getTicket,
  listMessages,
  listEvidence,
  listPolicies,
  listApprovals,
  listOrders,
  listRunEvents,
  listTickets,
  listReviewerTickets,
  login,
  logout,
  me,
  uploadEvidence,
} from "./client";
import type {
  CreateMessageData,
  CreateTicketData,
  ListMessagesData,
  ListEvidenceData,
  ListApprovalsData,
  ListOrdersData,
  ListRunEventsData,
  ListTicketsData,
  ListReviewerTicketsData,
  LoginData,
  UploadEvidenceData,
  ReviewerQueueResponse,
  ReviewerDecisionRequest,
  RunStatus,
  TicketStatus,
} from "./generated";

export const POLL_INTERVAL_MS = 4000;

const TERMINAL_TICKET_STATUSES: ReadonlySet<TicketStatus> = new Set([
  "resolved",
  "not_approved",
  "not_eligible",
  "escalated",
  "failed",
]);

export const queryKeys = {
  me: ["auth", "me"] as const,
  health: ["health"] as const,
  orders: ["orders"] as const,
  order: (orderId: string) => ["orders", orderId] as const,
  tickets: ["tickets"] as const,
  ticket: (ticketId: string) => ["tickets", ticketId] as const,
  messages: (ticketId: string) => ["tickets", ticketId, "messages"] as const,
  evidence: (ticketId: string) => ["tickets", ticketId, "evidence"] as const,
  reviewerQueue: (tab: ReviewerQueueTab, query: Omit<NonNullable<ListApprovalsData["query"]>, "tab">) => ["approvals", tab, query] as const,
  reviewerTickets: (query: NonNullable<ListReviewerTicketsData["query"]>) => ["reviewer-tickets", query] as const,
  policies: ["policies"] as const,
  policyDetail: (documentKey: string, version: string) => ["policies", documentKey, version] as const,
  approval: (approvalId: string) => ["approval-detail", approvalId] as const,
  escalation: (ticketId: string) => ["escalation-detail", ticketId] as const,
  ticketStatusTransition: (ticketId: string) => ["ticket-status-transition", ticketId] as const,
  run: (runId: string) => ["runs", runId] as const,
  runEvents: (runId: string, query: NonNullable<ListRunEventsData["query"]>) => ["runs", runId, "events", query] as const,
};

const TERMINAL_RUN_STATUSES: ReadonlySet<RunStatus> = new Set([
  "completed",
  "failed",
  "escalated",
]);

export type ReviewerQueueTab = ReviewerQueueResponse["tab"];

export function useReviewerQueue(
  tab: ReviewerQueueTab,
  query: Omit<NonNullable<ListApprovalsData["query"]>, "tab"> = {},
) {
  const visible = useDocumentVisible();
  return useQuery({
    queryKey: queryKeys.reviewerQueue(tab, query),
    queryFn: ({ signal }) => listApprovals({ ...query, tab }, { signal }),
    refetchInterval: visible ? POLL_INTERVAL_MS : false,
    refetchIntervalInBackground: false,
  });
}

export function useReviewerTickets(
  query: NonNullable<ListReviewerTicketsData["query"]>,
) {
  return useQuery({
    queryKey: queryKeys.reviewerTickets(query),
    queryFn: ({ signal }) => listReviewerTickets(query, { signal }),
  });
}

export function usePolicies() {
  return useQuery({
    queryKey: queryKeys.policies,
    queryFn: ({ signal }) => listPolicies({ signal }),
  });
}

export function usePolicyDetail(documentKey: string, version: string) {
  return useQuery({
    queryKey: queryKeys.policyDetail(documentKey, version),
    queryFn: ({ signal }) => getPolicy(documentKey, version, { signal }),
    enabled: documentKey.length > 0 && version.length > 0,
  });
}

export function useApproval(approvalId: string) {
  return useQuery({
    queryKey: queryKeys.approval(approvalId),
    queryFn: ({ signal }) => getApproval(approvalId, { signal }),
    enabled: approvalId.length > 0,
  });
}

export function useEscalation(ticketId: string) {
  return useQuery({
    queryKey: queryKeys.escalation(ticketId),
    queryFn: ({ signal }) => getEscalation(ticketId, { signal }),
    enabled: ticketId.length > 0,
  });
}

export function useDecideApproval(approvalId: string) {
  const cache = useQueryClient();
  return useMutation({
    mutationFn: (body: ReviewerDecisionRequest) => decideApproval(approvalId, body),
    onSuccess: async () => {
      await Promise.all([
        cache.invalidateQueries({ queryKey: queryKeys.approval(approvalId) }),
        cache.invalidateQueries({ queryKey: ["approvals"] }),
      ]);
    },
  });
}

export function useCreateReviewerNote(ticketId: string) {
  const cache = useQueryClient();
  return useMutation({
    mutationFn: (body: import("./generated").ReviewerNoteCreateRequest) => createReviewerNote(ticketId, body),
    onSuccess: async () => {
      await Promise.all([
        cache.invalidateQueries({ queryKey: queryKeys.escalation(ticketId) }),
        cache.invalidateQueries({ queryKey: ["approvals"] }),
      ]);
    },
  });
}

export function useDocumentVisible(): boolean {
  const [visible, setVisible] = useState(
    () => typeof document === "undefined" || document.visibilityState === "visible",
  );

  useEffect(() => {
    const updateVisibility = () => {
      setVisible(document.visibilityState === "visible");
    };
    document.addEventListener("visibilitychange", updateVisibility);
    return () => document.removeEventListener("visibilitychange", updateVisibility);
  }, []);

  return visible;
}

export function ticketPollingInterval(
  status: TicketStatus | undefined,
  visible: boolean,
): number | false {
  if (!visible || (status && TERMINAL_TICKET_STATUSES.has(status))) return false;
  return POLL_INTERVAL_MS;
}

export function runPollingInterval(
  status: RunStatus | undefined,
  visible: boolean,
): number | false {
  if (!visible || (status && TERMINAL_RUN_STATUSES.has(status))) return false;
  return POLL_INTERVAL_MS;
}

export type TicketStatusTransition = {
  announcement: string | null;
  animationTrigger: number;
};

type TicketStatusMarker = {
  status: TicketStatus;
  animationTrigger: number;
};

/** I keep the last announced status in the shared query cache so remounts do not replay it. */
export function useTicketStatusTransition(
  ticketId: string,
  status: TicketStatus | undefined,
  statusText: string | null | undefined,
): TicketStatusTransition {
  const queryClient = useQueryClient();
  const markerKey = useMemo(() => queryKeys.ticketStatusTransition(ticketId), [ticketId]);
  const [transition, setTransition] = useState<TicketStatusTransition>({
    announcement: null,
    animationTrigger: 0,
  });

  useQuery<TicketStatusMarker>({
    queryKey: markerKey,
    queryFn: async () => ({ status: status ?? "received", animationTrigger: 0 }),
    enabled: false,
    gcTime: Infinity,
  });

  useEffect(() => {
    if (!ticketId || !status) return;

    const previous = queryClient.getQueryData<TicketStatusMarker>(markerKey);
    if (!previous) {
      queryClient.setQueryData(markerKey, { status, animationTrigger: 0 });
      return;
    }
    if (previous.status === status) return;

    const next: TicketStatusMarker = {
      status,
      animationTrigger: previous.animationTrigger + 1,
    };
    queryClient.setQueryData(markerKey, next);
    setTransition({
      announcement: statusText ?? null,
      animationTrigger: next.animationTrigger,
    });
  }, [markerKey, queryClient, status, statusText, ticketId]);

  return transition;
}

export function useMe() {
  return useQuery({
    queryKey: queryKeys.me,
    queryFn: ({ signal }) => me({ signal }),
  });
}

export function useHealth() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: ({ signal }) => getHealth({ signal }),
  });
}

export function useOrders(query: NonNullable<ListOrdersData["query"]> = {}) {
  return useQuery({
    queryKey: [...queryKeys.orders, query],
    queryFn: ({ signal }) => listOrders(query, { signal }),
  });
}

export function useOrder(orderId: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.order(orderId),
    queryFn: ({ signal }) => getOrder(orderId, { signal }),
    enabled: enabled && orderId.length > 0,
  });
}

export function useTickets(query: NonNullable<ListTicketsData["query"]> = {}) {
  return useQuery({
    queryKey: [...queryKeys.tickets, query],
    queryFn: ({ signal }) => listTickets(query, { signal }),
  });
}

export function useTicket(ticketId: string) {
  const visible = useDocumentVisible();
  return useQuery({
    queryKey: queryKeys.ticket(ticketId),
    queryFn: ({ signal }) => getTicket(ticketId, { signal }),
    enabled: ticketId.length > 0,
    refetchInterval: (query) => ticketPollingInterval(query.state.data?.status, visible),
    refetchIntervalInBackground: false,
  });
}

export function useRun(runId: string, enabled = true) {
  const visible = useDocumentVisible();
  return useQuery({
    queryKey: queryKeys.run(runId),
    queryFn: ({ signal }) => getRun(runId, { signal }),
    enabled: enabled && runId.length > 0,
    refetchInterval: (query) => runPollingInterval(query.state.data?.status, visible),
    refetchIntervalInBackground: false,
  });
}

export function useRunEvents(
  runId: string,
  runStatus: RunStatus | undefined,
  query: NonNullable<ListRunEventsData["query"]> = {},
  enabled = true,
) {
  const visible = useDocumentVisible();
  return useQuery({
    queryKey: queryKeys.runEvents(runId, query),
    queryFn: ({ signal }) => listRunEvents(runId, query, { signal }),
    enabled: enabled && runId.length > 0,
    refetchInterval: runPollingInterval(runStatus, visible),
    refetchIntervalInBackground: false,
  });
}

export function useMessages(
  ticketId: string,
  query: NonNullable<ListMessagesData["query"]> = {},
) {
  return useQuery({
    queryKey: [...queryKeys.messages(ticketId), query],
    queryFn: ({ signal }) => listMessages(ticketId, query, { signal }),
  });
}

export function useEvidence(
  ticketId: string,
  query: NonNullable<ListEvidenceData["query"]> = {},
) {
  return useQuery({
    queryKey: [...queryKeys.evidence(ticketId), query],
    queryFn: ({ signal }) => listEvidence(ticketId, query, { signal }),
    enabled: ticketId.length > 0,
  });
}

export function useLogin() {
  const cache = useQueryClient();
  return useMutation({
    mutationFn: (body: LoginData["body"]) => login(body),
    onSuccess: (user) => {
      cache.clear();
      cache.setQueryData(queryKeys.me, user);
    },
  });
}

export function useLogout() {
  const cache = useQueryClient();
  return useMutation({
    mutationFn: logout,
    onMutate: async () => {
      await cache.cancelQueries();
      cache.clear();
    },
    onSuccess: () => cache.clear(),
  });
}

export function useCreateTicket() {
  const cache = useQueryClient();
  return useMutation({
    mutationFn: (body: CreateTicketData["body"]) => createTicket(body),
    onSuccess: () => cache.invalidateQueries({ queryKey: queryKeys.tickets }),
  });
}

export function useCreateMessage(ticketId: string) {
  const cache = useQueryClient();
  return useMutation({
    mutationFn: (body: CreateMessageData["body"]) => createMessage(ticketId, body),
    onSuccess: () => cache.invalidateQueries({ queryKey: queryKeys.messages(ticketId) }),
  });
}

export function useUploadEvidence(ticketId: string) {
  const cache = useQueryClient();
  return useMutation({
    mutationFn: (input: UploadEvidenceData["body"] & { onProgress?: (percent: number) => void }) => {
      const { onProgress, ...body } = input;
      return uploadEvidence(ticketId, body, { onProgress });
    },
    onSuccess: async () => {
      await Promise.all([
        cache.invalidateQueries({ queryKey: queryKeys.ticket(ticketId) }),
        cache.invalidateQueries({ queryKey: queryKeys.evidence(ticketId) }),
      ]);
    },
  });
}

export function useDownloadEvidence(ticketId: string) {
  return useMutation({
    mutationFn: (evidenceId: string) =>
      downloadEvidence(
        { ticket_id: ticketId, evidence_id: evidenceId },
      ),
  });
}
