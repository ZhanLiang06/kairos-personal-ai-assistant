import { attachmentUrl, getConversation } from "./api.js";
import { stepsFromHistory } from "./trace.js";

const POLL_MS = 1500;
// About a minute without any answer from the server.
const MAX_FAILURES = 40;

/** Rebuild displayable turns from stored conversation events. */
export function turnsFromHistory(events) {
  const turns = [];
  let pendingTools = [];

  for (const event of events) {
    if (event.event_type === "user_message") {
      turns.push({
        role: "user",
        text: event.content ?? "",
        saved: true,
        // A reopened thread has no blob URLs left, so stored images are
        // fetched back from the API by id.
        images: (event.attachments ?? []).map((attachment) => ({
          ...attachment,
          url: attachmentUrl(attachment.id),
        })),
      });
      pendingTools = [];
      continue;
    }
    // Calls and their results are separate rows in storage; the trace builder
    // pairs them back up, so both have to reach it.
    if (event.event_type === "tool_call" || event.event_type === "tool_result") {
      pendingTools.push(event);
      continue;
    }
    if (event.event_type === "assistant_message") {
      turns.push({ role: "assistant", text: event.content ?? "", steps: stepsFromHistory(pendingTools) });
      pendingTools = [];
      continue;
    }
    if (event.event_type === "run_error") {
      turns.push({ role: "error", text: event.content ?? "The run failed.", steps: [] });
      pendingTools = [];
    }
  }

  return turns;
}

/**
 * Wait until the server has finished answering a thread, and return its turns.
 *
 * For a reply this page is not streaming: the connection dropped, or the
 * thread was opened while it was being answered. The run carries on at the
 * server either way (src/conversations/runs.py). Returns null once aborted.
 */
export async function waitForReply(conversationId, signal) {
  let failures = 0;

  while (true) {
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    if (signal.aborted) return null;

    try {
      const detail = await getConversation(conversationId);
      if (signal.aborted) return null;
      if (!detail.running) return turnsFromHistory(detail.events);
      failures = 0;
    } catch (failure) {
      if (signal.aborted) return null;
      failures += 1;
      // Status 0 is still no connection. Anything else is a real answer.
      if (failure.status !== 0 || failures === MAX_FAILURES) throw failure;
    }
  }
}
