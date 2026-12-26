import { useEffect, useRef } from "react";
import { API_BASE_URL, CLIENT_ID } from "./api.js";

/**
 * Live updates from the user's other devices.
 *
 * One EventSource per tab listens on GET /api/events. The server announces
 * which topics changed ("finance", "conversations", "calendar", and
 * "usage" for the owner) and each
 * subscriber refetches its own data. src/api/live.py is the other half.
 *
 * Phones suspend background tabs and drop the connection, and the browser's
 * own reconnect gives no hint of what was missed. So whenever the stream
 * (re)opens, or the tab becomes visible again, every subscriber is told that
 * everything may have changed. A refetch is cheap; stale numbers are not.
 */

const ALL_TOPICS = ["finance", "conversations", "calendar", "usage"];
const listeners = new Set();
let source = null;
let opened = false;
let hiddenAt = 0;

function emit(change) {
  for (const listener of listeners) {
    try {
      listener(change);
    } catch {
      // One broken subscriber must not starve the others.
    }
  }
}

const everything = () => emit({ topics: ALL_TOPICS, catchUp: true });

function connect() {
  if (source || typeof EventSource === "undefined") return;

  source = new EventSource(`${API_BASE_URL}/api/events`, { withCredentials: true });

  source.addEventListener("ready", () => {
    // The first open needs nothing: every page has just fetched. A reopen
    // means the line was down, and something may have changed meanwhile.
    if (opened) everything();
    opened = true;
  });

  source.addEventListener("change", (event) => {
    let change;
    try {
      change = JSON.parse(event.data);
    } catch {
      return;
    }
    if (change.source && change.source === CLIENT_ID) return;
    emit(change);
  });

  // EventSource retries by itself after a network drop. It gives up for good
  // only on an HTTP error (a 401 once the sign-in lapses, say); then try again
  // later rather than never.
  source.addEventListener("error", () => {
    if (source?.readyState === EventSource.CLOSED) {
      source = null;
      setTimeout(() => listeners.size > 0 && connect(), 15000);
    }
  });
}

function disconnect() {
  source?.close();
  source = null;
}

if (typeof document !== "undefined") {
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") {
      hiddenAt = Date.now();
      return;
    }
    if (listeners.size === 0) return;
    // A glance away and back is not worth a round of refetches.
    if (hiddenAt && Date.now() - hiddenAt > 5000) everything();
    if (!source || source.readyState === EventSource.CLOSED) {
      source = null;
      connect();
    }
  });
  window.addEventListener("online", () => {
    if (listeners.size === 0) return;
    everything();
    if (!source || source.readyState === EventSource.CLOSED) {
      source = null;
      connect();
    }
  });
}

/**
 * Call `onChange(change)` when another device changes one of `topics`.
 * `change` is `{ topics, conversation_id?, catchUp? }`. The handler may change
 * between renders without reconnecting anything.
 */
export function useLiveUpdates(topics, onChange) {
  const handler = useRef(onChange);
  handler.current = onChange;
  const key = topics.join(",");

  useEffect(() => {
    const wanted = key.split(",");
    const listener = (change) => {
      if (change.topics?.some((topic) => wanted.includes(topic))) handler.current(change);
    };
    listeners.add(listener);
    connect();
    return () => {
      listeners.delete(listener);
      if (listeners.size === 0) {
        disconnect();
        opened = false;
      }
    };
  }, [key]);
}
