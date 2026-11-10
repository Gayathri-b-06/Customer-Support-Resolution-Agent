import { QueryClient } from "@tanstack/react-query";
import { ApiError } from "./client";

// I create this once so authentication changes can clear every screen's cached data.
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (failureCount, error) =>
        error instanceof ApiError &&
        error.code === "NETWORK_ERROR" &&
        failureCount < 1,
      refetchOnWindowFocus: false,
    },
  },
});
