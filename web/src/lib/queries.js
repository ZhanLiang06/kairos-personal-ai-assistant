import { keepPreviousData, QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import { getOverview } from "./api.js";
import { useLiveUpdates } from "./live.js";

/**
 * Data from the API is read with TanStack Query, which shares one copy of each
 * answer between the components that need it.
 *
 * The first part of a query's key is its topic, the same name the server uses
 * to announce a change: "finance", "conversations", "calendar" or "usage".
 * Refreshing a topic refetches whatever is on screen under it.
 */
const TOPICS = ["finance", "conversations", "calendar", "usage"];

export const createQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: {
        // Failures are shown at once. Coming back to the tab or back online is
        // already handled by live.js.
        retry: false,
        refetchOnWindowFocus: false,
        refetchOnReconnect: false,
        // Ask the server even when the browser believes it is offline, which
        // it can do while the API on this machine is perfectly reachable.
        networkMode: "always",
      },
    },
  });

/** Returns `refresh(topic)`. */
export function useRefresh() {
  const client = useQueryClient();
  return useCallback(
    async (topic) => {
      // An answer already on its way may be older than the change. Without the
      // cancel, a query loading for the first time would settle for it.
      await client.cancelQueries({ queryKey: [topic] });
      await client.invalidateQueries({ queryKey: [topic] });
    },
    [client],
  );
}

/** Refetch what the user's other devices change. Used once, for the whole app. */
export function useLiveRefresh() {
  const refresh = useRefresh();
  useLiveUpdates(TOPICS, (change) => change.topics.forEach(refresh));
}

/** A month's totals, budgets and lists. The last month stays up while it loads. */
export function useOverview(month) {
  return useQuery({
    queryKey: ["finance", "overview", month],
    queryFn: () => getOverview(month),
    placeholderData: keepPreviousData,
  });
}
