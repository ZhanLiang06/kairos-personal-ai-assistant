import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { ApiError, getConversation, stopRun, streamChat } from "../lib/api.js";
import { renderApp } from "../testing.jsx";
import ChatPage from "./ChatPage.jsx";

vi.mock("../lib/api.js", async (original) => ({
  ...(await original()),
  getConversation: vi.fn(),
  stopRun: vi.fn(),
  streamChat: vi.fn(),
}));
vi.mock("../lib/live.js");
vi.mock("../components/ContextStrip.jsx", () => ({ default: () => null }));

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  stopRun.mockResolvedValue(null);
});

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

const said = (event_type, content) => ({ event_type, content });
const saved = (running, ...events) => ({ running, events });
const ASKED = said("user_message", "lunch 12");
const REPLIED = said("assistant_message", "Recorded lunch.");

/** The part of Workspace that decides which thread is open. */
function Page({ first = null }) {
  const [conversationId, setConversationId] = useState(first);
  return (
    <>
      <button onClick={() => setConversationId(null)}>new thread</button>
      <button onClick={() => setConversationId(streamChat.mock.calls[0][0].newConversationId)}>
        reopen
      </button>
      <ChatPage
        conversationId={conversationId}
        setConversationId={setConversationId}
        onThreadsChanged={() => {}}
        context={{}}
        me={{}}
      />
    </>
  );
}

function send(text) {
  fireEvent.change(screen.getByRole("textbox"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "send" }));
}

const dropped = () => Promise.reject(new TypeError("Load failed"));

test("a dropped connection waits for the reply instead of failing", async () => {
  streamChat.mockImplementation(dropped);
  getConversation.mockResolvedValueOnce(saved(true, ASKED));
  getConversation.mockResolvedValue(saved(false, ASKED, REPLIED));

  renderApp(<Page />);
  send("lunch 12");

  expect(await screen.findByText("Recorded lunch.", {}, { timeout: 8000 })).toBeTruthy();
  expect(screen.queryByText("Load failed")).toBeNull();
}, 10000);

test("a stream that ends without a reply is a dropped one", async () => {
  streamChat.mockResolvedValue(undefined);
  getConversation.mockResolvedValue(saved(false, ASKED, REPLIED));

  renderApp(<Page />);
  send("lunch 12");

  expect(await screen.findByText("Recorded lunch.", {}, { timeout: 4000 })).toBeTruthy();
});

test("a second try after a lost message is recovered too", async () => {
  streamChat.mockImplementation(dropped);
  getConversation.mockRejectedValueOnce(new ApiError("Conversation not found.", 404));
  getConversation.mockResolvedValue(saved(false, ASKED, REPLIED));

  renderApp(<Page />);
  send("lunch 12");
  await screen.findByRole("alert", {}, { timeout: 4000 });
  send("lunch 12");

  expect(await screen.findByText("Recorded lunch.", {}, { timeout: 4000 })).toBeTruthy();
}, 10000);

test("a message that never arrived says so", async () => {
  streamChat.mockImplementation(dropped);
  getConversation.mockRejectedValue(new ApiError("Conversation not found.", 404));

  renderApp(<Page />);
  send("lunch 12");

  expect((await screen.findByRole("alert", {}, { timeout: 4000 })).textContent).toMatch(/didn't reach/);
});

test("in an older thread, the previous reply is not mistaken for the new one", async () => {
  streamChat.mockImplementation(dropped);
  getConversation.mockResolvedValue(saved(false, ASKED, REPLIED));

  renderApp(<Page first="older" />);
  await screen.findByText("Recorded lunch.");
  send("dinner 20");

  expect((await screen.findByRole("alert", {}, { timeout: 4000 })).textContent).toMatch(/didn't reach/);
});

test("a thread started here can be left and opened again", async () => {
  streamChat.mockImplementation(async ({ newConversationId, onFrame }) => {
    onFrame("status", { code: "conversation_ready", conversation_id: newConversationId });
    onFrame("final", { reply: "Recorded lunch." });
  });
  getConversation.mockResolvedValue(saved(false, ASKED, REPLIED));

  renderApp(<Page />);
  send("lunch 12");
  await screen.findByText("Recorded lunch.");

  fireEvent.click(screen.getByText("new thread"));
  await waitFor(() => expect(screen.queryByText("Recorded lunch.")).toBeNull());
  fireEvent.click(screen.getByText("reopen"));

  expect(await screen.findByText("Recorded lunch.")).toBeTruthy();
});

test("opening a thread that is still being answered shows the reply when it lands", async () => {
  getConversation.mockResolvedValueOnce(saved(true, ASKED));
  getConversation.mockResolvedValue(saved(false, ASKED, REPLIED));

  renderApp(<Page first="running" />);

  expect(await screen.findByText("lunch 12")).toBeTruthy();
  expect(await screen.findByText("Recorded lunch.", {}, { timeout: 4000 })).toBeTruthy();
});

test("a message sent before its thread has loaded is followed only once", async () => {
  let load;
  getConversation.mockReturnValueOnce(new Promise((resolve) => { load = resolve; }));
  getConversation.mockResolvedValue(saved(false, ASKED, REPLIED));
  streamChat.mockReturnValue(new Promise(() => {}));

  renderApp(<Page first="older" />);
  send("lunch 12");
  load(saved(true, ASKED));

  expect(await screen.findByText("Recorded lunch.", {}, { timeout: 4000 })).toBeTruthy();
  expect(streamChat.mock.calls[0][0].signal.aborted).toBe(true);
});

test("stop also stops the run on the server", async () => {
  streamChat.mockImplementation(({ signal }) =>
    new Promise((_, reject) => {
      signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
    }),
  );

  renderApp(<Page />);
  send("lunch 12");
  fireEvent.click(await screen.findByRole("button", { name: "stop" }));

  expect(stopRun).toHaveBeenCalledWith(streamChat.mock.calls[0][0].newConversationId);
});
