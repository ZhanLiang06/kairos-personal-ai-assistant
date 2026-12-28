import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";

import HeaderRail from "./components/HeaderRail.jsx";
import { ContextRail } from "./components/ContextStrip.jsx";
import ThreadSidebar from "./components/ThreadSidebar.jsx";
import ConfirmDialog from "./components/ConfirmDialog.jsx";
import { useToast } from "./components/Toast.jsx";
import ChatPage from "./pages/ChatPage.jsx";
import FinancePage from "./pages/finance/FinancePage.jsx";
import UsagePage from "./pages/usage/UsagePage.jsx";
import { deleteConversation, disconnectCalendar, listConversations, saveReportSettings } from "./lib/api.js";
import { useLiveUpdates } from "./lib/live.js";
import { useLiveRefresh, useRefresh } from "./lib/queries.js";
import { useContextData } from "./lib/useContextData.js";

// What Google's consent screen sends back as ?calendar=..., and what to say.
const CALENDAR_OUTCOMES = {
  connected: { message: "Google Calendar connected.", tone: "good" },
  denied: { message: "Calendar not connected: access wasn't granted.", tone: "warn" },
  error: { message: "Couldn't connect Google Calendar. Try again.", tone: "bad" },
};

/** Kairos itself, once someone is signed in and has accepted the terms. */
export default function Workspace({ me, refreshMe, theme, mode, setTheme, toggleMode, path, navigate }) {
  const [conversationId, setConversationId] = useState(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [pendingThread, setPendingThread] = useState(null);

  const toast = useToast();

  // A thread, purchase or event changed on another device.
  useLiveRefresh();
  const refresh = useRefresh();

  const threads = useQuery({ queryKey: ["conversations"], queryFn: listConversations }).data ?? [];
  const refreshThreads = useCallback(() => refresh("conversations"), [refresh]);

  // The landing tiles and the retracted header rail read the same snapshot.
  const context = useContextData();

  const [confirmDisconnect, setConfirmDisconnect] = useState(false);

  // The skin lives in this browser; the report emails are drawn on the server.
  // Tell it whenever the look changes, so the next email matches. Best effort:
  // a failed sync only means the email uses the previous skin.
  useEffect(() => {
    saveReportSettings({ skin: theme, mode }).catch(() => {});
  }, [theme, mode]);

  // Coming back from Google's consent screen: say how it went, then drop the
  // parameter so a refresh doesn't say it again.
  useEffect(() => {
    const url = new URL(window.location.href);
    const outcome = CALENDAR_OUTCOMES[url.searchParams.get("calendar")];
    if (!outcome) return;

    toast.show(outcome);
    url.searchParams.delete("calendar");
    window.history.replaceState({}, "", url.pathname + url.search + url.hash);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const removeCalendar = useCallback(async () => {
    setConfirmDisconnect(false);
    try {
      await disconnectCalendar();
      toast.show({ message: "Google Calendar disconnected.", tone: "warn" });
    } catch (failure) {
      toast.show({ message: `Could not disconnect: ${failure.message}`, tone: "bad" });
    } finally {
      refreshMe();
      refresh("calendar");
    }
  }, [toast, refreshMe, refresh]);

  // Calendar connected or disconnected elsewhere: the account says which.
  useLiveUpdates(["calendar"], (change) => {
    if (!change.catchUp) refreshMe();
  });

  const openThread = useCallback(
    (id) => {
      setConversationId(id);
      setDrawerOpen(false);
      navigate("/");
    },
    [navigate],
  );

  const newThread = useCallback(() => {
    setConversationId(null);
    setDrawerOpen(false);
    navigate("/");
  }, [navigate]);

  // Threads are hard-deleted: the events go with them, so the agent could not
  // rebuild the conversation even if we kept the row. The dialog says so, and
  // the toast that follows offers no undo, because there is none to offer.
  const askRemoveThread = useCallback((thread) => setPendingThread(thread), []);

  const removeThread = useCallback(async () => {
    const thread = pendingThread;
    if (!thread) return;
    setPendingThread(null);

    try {
      await deleteConversation(thread.id);
      if (thread.id === conversationId) setConversationId(null);
      toast.show({ message: `Deleted "${thread.title || "Untitled thread"}".`, tone: "warn" });
    } catch (failure) {
      toast.show({ message: `Could not delete the thread: ${failure.message}`, tone: "bad" });
    } finally {
      refreshThreads();
    }
  }, [pendingThread, conversationId, refreshThreads, toast]);

  const onFinance = path === "/finance";
  // For anyone else the address is just the chat page; the API refuses them too.
  const onUsage = path === "/usage" && me.role === "owner";

  return (
    <div className="flex h-full">
      <div className="atmosphere" aria-hidden="true" />

      <ThreadSidebar
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        threads={threads}
        activeId={conversationId}
        onOpen={openThread}
        onDelete={askRemoveThread}
        onNew={newThread}
        navigate={navigate}
        path={path}
        theme={theme}
        me={me}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <HeaderRail
          theme={theme}
          mode={mode}
          setTheme={setTheme}
          toggleMode={toggleMode}
          path={path}
          navigate={navigate}
          onOpenThreads={() => setDrawerOpen(true)}
          onNewThread={newThread}
          me={me}
          onDisconnectCalendar={() => setConfirmDisconnect(true)}
          rail={
            !onFinance && !onUsage && conversationId ? (
              <ContextRail today={context.today} overview={context.overview} />
            ) : null
          }
        />

        {onFinance ? (
          <FinancePage theme={theme} />
        ) : onUsage ? (
          <UsagePage />
        ) : (
          <ChatPage
            theme={theme}
            navigate={navigate}
            conversationId={conversationId}
            setConversationId={setConversationId}
            onThreadsChanged={refreshThreads}
            context={context}
            me={me}
          />
        )}
      </div>

      <ConfirmDialog
        open={pendingThread !== null}
        title="Delete this thread?"
        detail={`"${pendingThread?.title || "Untitled thread"}" and everything in it goes for good. This cannot be undone.`}
        confirmLabel="delete"
        onConfirm={removeThread}
        onCancel={() => setPendingThread(null)}
      />

      <ConfirmDialog
        open={confirmDisconnect}
        title="Disconnect Google Calendar?"
        detail="Kairos loses access to your calendar, and Google is told to revoke it. Your events stay where they are, and you can connect again at any time."
        confirmLabel="disconnect"
        tone="warn"
        onConfirm={removeCalendar}
        onCancel={() => setConfirmDisconnect(false)}
      />
    </div>
  );
}
