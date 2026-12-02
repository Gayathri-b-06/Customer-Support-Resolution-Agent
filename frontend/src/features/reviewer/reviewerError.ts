import { ApiError } from "../../api/client";

const REVIEWER_ERROR_TEXT: Readonly<Record<string, string>> = {
  APPROVAL_EXPIRED: "This approval has expired. The latest details have been refreshed.",
  APPROVAL_ALREADY_DECIDED: "A decision is already saved. The latest details have been refreshed.",
  APPROVAL_FORBIDDEN: "You cannot decide an approval connected to your account.",
  FORBIDDEN: "You cannot perform this reviewer action.",
  TICKET_NOT_ESCALATED: "This ticket is no longer escalated. The latest details have been refreshed.",
  INVALID_NOTE: "The note must contain text and be no longer than 4,000 characters.",
};

export function reviewerActionError(error: unknown): string {
  if (error instanceof ApiError) {
    return REVIEWER_ERROR_TEXT[error.code]
      ?? (error.status === 422
        ? "Check the reason or note and try again."
        : "The action could not be completed. The latest details have been refreshed.");
  }
  return "The action could not be completed. The latest details have been refreshed.";
}
