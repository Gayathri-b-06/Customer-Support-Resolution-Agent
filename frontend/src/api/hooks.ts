import {
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  createMessage,
  createTicket,
  downloadEvidence,
  getHealth,
  getOrder,
  getTicket,
  listMessages,
  listEvidence,
  listOrders,
  listTickets,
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
  ListOrdersData,
  ListTicketsData,
  LoginData,
  UploadEvidenceData,
} from "./generated";

export const queryKeys = {
  me: ["auth", "me"] as const,
  health: ["health"] as const,
  orders: ["orders"] as const,
  order: (orderId: string) => ["orders", orderId] as const,
  tickets: ["tickets"] as const,
  ticket: (ticketId: string) => ["tickets", ticketId] as const,
  messages: (ticketId: string) => ["tickets", ticketId, "messages"] as const,
  evidence: (ticketId: string) => ["tickets", ticketId, "evidence"] as const,
};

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
  return useQuery({
    queryKey: queryKeys.ticket(ticketId),
    queryFn: ({ signal }) => getTicket(ticketId, { signal }),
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
    mutationFn: (body: UploadEvidenceData["body"]) => uploadEvidence(ticketId, body),
    onSuccess: async () => {
      await Promise.all([
        cache.invalidateQueries({ queryKey: queryKeys.ticket(ticketId) }),
        cache.invalidateQueries({ queryKey: queryKeys.evidence(ticketId) }),
      ]);
    },
  });
}

export function useDownloadEvidence(ticketId: string, evidenceId: string) {
  return useMutation({
    mutationFn: (options?: { signal?: AbortSignal }) =>
      downloadEvidence(
        { ticket_id: ticketId, evidence_id: evidenceId },
        options,
      ),
  });
}
