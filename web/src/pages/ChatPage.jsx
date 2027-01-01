import { useCallback, useEffect, useRef, useState } from "react";

import ContextStrip from "../components/ContextStrip.jsx";
import Composer from "../components/Composer.jsx";
import Message from "../components/Message.jsx";
import RunTrace from "../components/RunTrace.jsx";
import { getConversation, newId, stopRun, streamChat } from "../lib/api.js";
import { useLiveUpdates } from "../lib/live.js";
import {
  filesToAttachments,
  releaseAttachments,
  toRequestImages,
} from "../lib/attachments.js";
import { greeting, longDate } from "../lib/format.js";
import { turnsFromHistory, waitForReply } from "../lib/thread.js";
import { stepsFromEvents } from "../lib/trace.js";

// Each opener needs its feature: a member without the owner's vault gets no
// notes or todos chip, and no calendar chip until they connect one.
const OPENERS = [
  { label: "notes", needs: "notes", prompt: "What did I write about the Goreal internship?" },
  { label: "todos", needs: "todos", prompt: "What's left on my todo list today?" },
  { label: "calendar", needs: "calendar", prompt: "What does my week look like?" },
  { label: "spending", needs: "finance", prompt: "Where did my money go this week?" },
];

const NOT_SENT = "The connection dropped and your message didn't reach Kairos. Send it again.";
const MAYBE_SENT =
  "Kairos can't be reached. Your message may have gone through, so check the thread list before sending it again.";
const CUT_OFF = "Kairos stopped before it finished this reply.";

/** How many of the messages on screen are known to be stored at the server. */
const countSaved = (turns) => turns.filter((turn) => turn.role === "user" && turn.saved).length;

/**
 * The connection dropped during a run: the thread's turns, once it is answered.
 * Throws when the message never arrived, or the server cannot be reached.
 */
async function recoverReply(threadId, savedBefore, signal) {
  const turns = await waitForReply(threadId, signal).catch((failure) => {
    throw new Error(failure.status === 404 ? NOT_SENT : MAYBE_SENT);
  });
  if (turns === null) return null;

  if (countSaved(turns) <= savedBefore) throw new Error(NOT_SENT);
  if (turns.at(-1).role === "user") return [...turns, { role: "error", text: CUT_OFF }];
  return turns;
}

const pendingTurn = () => ({ role: "assistant", text: "", events: [], steps: [], totalMs: 0 });

export default function ChatPage({
  theme,
  navigate,
  conversationId,
  setConversationId,
  onThreadsChanged,
  context,
  me,
}) {
  const openers = OPENERS.filter((opener) => me?.capabilities?.[opener.needs]);
  const [draft, setDraft] = useState("");
  const [attachments, setAttachments] = useState([]);
  const [turns, setTurns] = useState([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState(null);

  // The run on screen: { controller, threadId }, or null. Aborting only stops
  // this page listening; the server finishes the reply unless it is told to stop.
  const runRef = useRef(null);
  const endRef = useRef(null);
  const composerRef = useRef(null);

  // Every blob URL this page has minted. A sent image leaves the composer but
  // stays on screen in its turn, so the composer list alone is not enough to
  // know what still needs releasing when the page goes.
  const blobsRef = useRef([]);

  // A run on a fresh thread reports its new id mid-stream. That id must not be
  // mistaken for the user opening a different thread, or the history load
  // would wipe the turns the run is still writing. Only that one change is
  // skipped: opening the same thread later has to load it.
  const selfAssigned = useRef(null);

  const started = turns.length > 0;

  /* --- thread loading ---------------------------------------------------- */

  /** Mark a run as the one on screen, in place of any other. */
  const beginRun = useCallback((threadId) => {
    runRef.current?.controller.abort();
    const run = { controller: new AbortController(), threadId };
    runRef.current = run;
    setRunning(true);
    return run;
  }, []);

  const endRun = useCallback((run) => {
    // Another thread may have been opened meanwhile, with a run of its own.
    if (runRef.current !== run) return;
    runRef.current = null;
    setRunning(false);
  }, []);

  useEffect(() => {
    if (conversationId && conversationId === selfAssigned.current) {
      selfAssigned.current = null;
      return;
    }

    if (runRef.current) {
      runRef.current.controller.abort();
      endRun(runRef.current);
    }
    setError(null);
    if (!conversationId) {
      setTurns([]);
      return;
    }

    let live = true;
    const open = async () => {
      const detail = await getConversation(conversationId);
      if (!live) return;
      const saved = turnsFromHistory(detail.events);
      if (!detail.running) {
        setTurns(saved);
        return;
      }

      setTurns([...saved, pendingTurn()]);
      const run = beginRun(conversationId);
      try {
        const answered = await waitForReply(conversationId, run.controller.signal);
        if (answered) setTurns(answered);
      } finally {
        endRun(run);
      }
    };
    open().catch(() => live && setError("That thread could not be opened."));

    return () => {
      live = false;
    };
  }, [conversationId, beginRun, endRun]);

  // The open thread moved on another device: a message sent from the phone
  // shows up on the laptop, and the reply after it. Not while this tab is
  // running its own turn, which would be overwritten mid-stream. Reloading
  // from history drops this tab's live step timings, so it only happens when
  // the stored thread has turns that are not on screen.
  useLiveUpdates(["conversations"], (change) => {
    if (!conversationId || running) return;
    if (!change.catchUp && change.conversation_id !== conversationId) return;

    getConversation(conversationId)
      .then((detail) => {
        // A run may have started here while this was loading.
        if (runRef.current) return;
        const next = turnsFromHistory(detail.events);
        setTurns((current) => (next.length === current.length ? current : next));
      })
      .catch((failure) => {
        // Deleted on the other device: fall back to a fresh thread.
        if (failure.status === 404) setConversationId(null);
      });
  });

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns, running]);

  useEffect(() => () => runRef.current?.controller.abort(), []);

  useEffect(() => () => releaseAttachments(blobsRef.current), []);

  /* --- attaching --------------------------------------------------------- */

  const attachFiles = useCallback(
    async (files) => {
      const { attachments: added, rejections } = await filesToAttachments(
        files,
        attachments.length,
      );

      blobsRef.current.push(...added);
      if (added.length > 0) setAttachments((current) => [...current, ...added]);
      // Say why something was dropped; silently ignoring it looks like a bug.
      setError(rejections.length > 0 ? rejections.join(" ") : null);
    },
    [attachments.length],
  );

  const removeAttachment = useCallback((id) => {
    setAttachments((current) => {
      const going = current.find((attachment) => attachment.id === id);
      if (going) releaseAttachments([going]);
      return current.filter((attachment) => attachment.id !== id);
    });
  }, []);

  // Enter puts the cursor in the composer from anywhere on the page, so you can
  // start typing without reaching for the mouse. It stays out of the way when
  // you are already in a field, or using Enter to press something.
  useEffect(() => {
    const onKey = (event) => {
      if (event.key !== "Enter" || event.metaKey || event.ctrlKey || event.altKey) return;

      const active = document.activeElement;
      const tag = active?.tagName;
      if (
        tag === "TEXTAREA" ||
        tag === "INPUT" ||
        tag === "SELECT" ||
        tag === "BUTTON" ||
        tag === "A" ||
        active?.isContentEditable
      ) {
        return;
      }

      event.preventDefault();
      composerRef.current?.focus();
    };

    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  /* --- sending ----------------------------------------------------------- */

  const send = useCallback(
    async (text) => {
      const message = (text ?? draft).trim();
      const outgoing = attachments;
      // An image on its own is a complete message, so an empty draft is only
      // a reason to stop when nothing is attached either.
      if ((message === "" && outgoing.length === 0) || running) return;

      setDraft("");
      setAttachments([]);
      setError(null);
      setRunning(true);
      setTurns((current) => [
        ...current,
        {
          role: "user",
          text: message,
          // Shown from the local blob until the run reports what the server
          // read off them; nothing is re-fetched for a turn already on screen.
          images: outgoing.map((attachment) => ({
            id: attachment.id,
            name: attachment.name,
            url: attachment.previewUrl,
          })),
        },
        pendingTurn(),
      ]);

      const patchLast = (change) =>
        setTurns((current) => {
          const next = [...current];
          const last = next[next.length - 1];
          next[next.length - 1] = { ...last, ...change(last) };
          return next;
        });

      // The user turn sits directly behind the assistant turn being written.
      const patchUserTurn = (change) =>
        setTurns((current) => {
          const next = [...current];
          const index = next.length - 2;
          if (index < 0) return current;
          next[index] = { ...next[index], ...change(next[index]) };
          return next;
        });

      // A new thread's id is picked here, not by the server, so the thread can
      // be found again even when the line drops before the first event.
      const newConversationId = conversationId ? null : newId();
      let shown = conversationId !== null;
      const showNewThread = (id) => {
        if (shown) return;
        shown = true;
        selfAssigned.current = id;
        setConversationId(id);
      };
      const run = beginRun(conversationId ?? newConversationId);
      const { signal } = run.controller;
      const savedBefore = countSaved(turns);
      let answered = false;

      try {
        await streamChat({
          message,
          conversationId,
          newConversationId,
          images: toRequestImages(outgoing),
          signal,
          onFrame: (name, data) => {
            if (name === "status") {
              if (data.code === "conversation_ready") {
                run.threadId = data.conversation_id;
                showNewThread(data.conversation_id);
                return;
              }
              if (data.code === "conversation_title_updated") {
                onThreadsChanged();
                return;
              }
              if (data.code === "images_read") {
                // Keep the local preview URL: it is already loaded, and the
                // stored file is the same picture. Only what was read is new.
                patchUserTurn((turn) => ({
                  images: (turn.images ?? []).map((image, index) => ({
                    ...image,
                    ...(data.attachments?.[index] ?? {}),
                    url: image.url,
                  })),
                }));
                return;
              }

              // By now the message itself is stored.
              if (data.code === "agent_started") patchUserTurn(() => ({ saved: true }));

              patchLast((last) => {
                const events = [...last.events, data];
                return {
                  events,
                  steps: stepsFromEvents(events),
                  totalMs: data.elapsed_ms ?? last.totalMs,
                };
              });
              return;
            }

            if (name === "final") {
              answered = true;
              patchLast((last) => ({
                text: data.reply || "The run finished without a reply.",
                totalMs: data.elapsed_ms ?? last.totalMs,
              }));
              return;
            }

            if (name === "error") {
              answered = true;
              patchLast(() => ({ role: "error", text: data.detail ?? "The run failed." }));
            }
          },
        });
        // Some networks end a dropped connection as if it were complete.
        if (!answered) throw new Error("The stream ended before the reply.");
        onThreadsChanged();
      } catch (streamError) {
        if (signal.aborted) return;

        // A status is the server's own refusal. Without one the line dropped,
        // and the reply is still being written at the other end.
        try {
          if (streamError.status) throw streamError;
          const recovered = await recoverReply(run.threadId, savedBefore, signal);
          if (signal.aborted) return;
          showNewThread(run.threadId);
          setTurns(recovered);
          onThreadsChanged();
        } catch (failure) {
          if (signal.aborted) return;
          setError(failure.message);
          patchLast(() => ({ role: "error", text: failure.message }));
        }
      } finally {
        endRun(run);
        // Land the cursor back in the composer so the next message needs no click.
        composerRef.current?.focus();
      }
    },
    [draft, attachments, running, turns, conversationId, setConversationId, onThreadsChanged, beginRun, endRun],
  );

  const stop = useCallback(() => {
    const run = runRef.current;
    if (!run) return;
    // Best effort: with no connection the run finishes, and the reply is
    // there when the thread is next opened.
    stopRun(run.threadId).catch(() => {});
    run.controller.abort();
    endRun(run);
  }, [endRun]);

  /* --- render ------------------------------------------------------------ */

  return (
    <>
      <main className="scroll-thin relative z-10 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-3xl px-4 pb-4">
          {!started ? (
            <div className="flex min-h-[calc(100dvh-9rem)] flex-col justify-center gap-6 py-8">
              <div className="animate-rise">
                <ContextStrip {...context} theme={theme} navigate={navigate} />
              </div>

              <div className="animate-rise" style={{ animationDelay: "60ms" }}>
                <p className="label mb-1.5">{longDate()}</p>
                <h1 className="display text-[34px] sm:text-[44px]">{greeting()}, {me?.display_name}</h1>
              </div>

              <div className="animate-rise" style={{ animationDelay: "120ms" }}>
                <Composer
                  value={draft}
                  onChange={setDraft}
                  onSubmit={send}
                  onStop={stop}
                  running={running}
                  theme={theme}
                  fieldRef={composerRef}
                  attachments={attachments}
                  onAttachFiles={attachFiles}
                  onRemoveAttachment={removeAttachment}
                  onError={setError}
                  autoFocus
                />
                {error && (
                  <p className="data mt-2 text-[11px]" style={{ color: "var(--pace-over)" }}>
                    {error}
                  </p>
                )}
                <div className="mt-3 flex flex-wrap gap-2">
                  {openers.map((opener) => (
                    <button
                      key={opener.label}
                      type="button"
                      onClick={() => send(opener.prompt)}
                      className="btn"
                    >
                      {opener.label}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <div className="space-y-5 py-6">
              {turns.map((turn, index) => (
                <div key={index}>
                  <Message role={turn.role} text={turn.text} images={turn.images} />
                  {turn.role !== "user" && (
                    <RunTrace
                      steps={turn.steps ?? []}
                      totalMs={turn.totalMs}
                      theme={theme}
                      running={running && index === turns.length - 1}
                    />
                  )}
                </div>
              ))}
              <div ref={endRef} />
            </div>
          )}
        </div>
      </main>

      {started && (
        <div
          className="safe-bottom relative z-20 border-t px-3 py-3 sm:px-4"
          style={{ borderColor: "var(--line)", background: "var(--scrim)" }}
        >
          <div className="mx-auto w-full max-w-3xl">
            {error && (
              <p className="data mb-2 text-[11px]" style={{ color: "var(--pace-over)" }}>
                {error}
              </p>
            )}
            <Composer
              value={draft}
              onChange={setDraft}
              onSubmit={send}
              onStop={stop}
              running={running}
              theme={theme}
              fieldRef={composerRef}
              attachments={attachments}
              onAttachFiles={attachFiles}
              onRemoveAttachment={removeAttachment}
              onError={setError}
            />
          </div>
        </div>
      )}
    </>
  );
}
