import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import Card from "../../components/Card.jsx";
import ConfirmDialog from "../../components/ConfirmDialog.jsx";
import { useToast } from "../../components/Toast.jsx";
import {
  explainPeriod,
  listTransactions,
  removeAutoDebit,
  removeBudget,
  removeTransaction,
  restoreAutoDebit,
  restoreTransaction,
} from "../../lib/api.js";
import {
  bare,
  daysInMonth,
  display,
  fullDate,
  monthKey,
  monthLabel,
  shiftMonth,
  shortDate,
} from "../../lib/format.js";
import { useOverview, useRefresh } from "../../lib/queries.js";
import { useDebounced } from "../../lib/useDebounced.js";
import AutoDebitDialog from "./AutoDebitDialog.jsx";
import AutoDebits from "./AutoDebits.jsx";
import Budgets from "./Budgets.jsx";
import CategoryManager from "./CategoryManager.jsx";
import Classification from "./Classification.jsx";
import DailyChart from "./DailyChart.jsx";
import Goal from "./Goal.jsx";
import Reports from "./Reports.jsx";
import StatRow from "./StatRow.jsx";
import TransactionDialog from "./TransactionDialog.jsx";
import TransactionList from "./TransactionList.jsx";

/** A month's transactions, narrowed by category and by what is searched for. */
function useTransactions(month, category, search) {
  return useQuery({
    queryKey: ["finance", "transactions", month, category, search],
    queryFn: async () => {
      const params = { start: `${month}-01`, end: `${month}-${daysInMonth(month)}`, limit: 200 };
      if (category) params.category = category;
      if (search) params.search = search;
      return (await listTransactions(params)).transactions;
    },
  });
}

export default function FinancePage({ theme }) {
  const [month, setMonth] = useState(monthKey);
  const { data: overview, error } = useOverview(month);

  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("");
  const settledSearch = useDebounced(search, 250);
  const { data: rows = [], isPending: rowsLoading } = useTransactions(month, filter, settledSearch);

  const [commentary, setCommentary] = useState(null);
  const [explaining, setExplaining] = useState(false);

  const refreshTopic = useRefresh();
  const refresh = () => refreshTopic("finance");
  const toast = useToast();

  // The deletion waiting for a yes. It holds the dialog's words and the action,
  // so one dialog serves everything that can be deleted here.
  const [pending, setPending] = useState(null);

  // `null` closed, `{ row: null }` recording a new one, `{ row }` correcting
  // that one. One piece of state, so the sheet cannot be in two of those at
  // once and cannot be open with nothing to show.
  const [editor, setEditor] = useState(null);
  const openNew = () => setEditor({ row: null });

  // The same three states, for the auto debit sheet.
  const [autoDebitEditor, setAutoDebitEditor] = useState(null);

  function onSaved(saved, mode) {
    setEditor(null);
    toast.show({
      message:
        mode === "create"
          ? `Recorded ${bare(saved.amount)} on ${saved.category}.`
          : `Updated ${saved.code}.`,
      tone: "good",
    });
    refresh();
  }

  function onAutoDebitSaved(saved, mode) {
    setAutoDebitEditor(null);
    const next = saved.next_due_on ? `Next debit ${fullDate(saved.next_due_on)}.` : "It has ended.";
    toast.show({
      message: `${mode === "create" ? "Set up" : "Updated"} ${saved.name}. ${next}`,
      tone: "good",
    });
    refresh();
  }

  /** Say something was removed, with a button that brings it back. */
  function showUndo(message, name, restore) {
    async function undo() {
      try {
        await restore();
        toast.show({ message: `Restored ${name}.`, tone: "good" });
      } catch (failure) {
        toast.show({ message: `Could not restore: ${failure.message}`, tone: "bad" });
      } finally {
        refresh();
      }
    }
    toast.show({ message, tone: "warn", action: { label: "undo", run: undo } });
  }

  function askDeleteTransaction(row) {
    const sign = row.direction === "income" ? "+" : "−";
    const note = row.note ? ` · ${row.note}` : "";
    setPending({
      title: "Delete this transaction?",
      detail: `${shortDate(row.occurred_at)} · ${row.category} · ${sign}${bare(row.amount)}${note}`,
      confirmLabel: "delete",
      run: async () => {
        await removeTransaction(row.code);
        showUndo(`Deleted ${row.code}.`, row.code, () => restoreTransaction(row.code));
      },
    });
  }

  function askRemoveAutoDebit(item) {
    setPending({
      title: "Stop this auto debit?",
      detail: `${item.name} · ${display(item.amount)} ${item.frequency}. What it already recorded stays.`,
      confirmLabel: "stop",
      run: async () => {
        const stopped = await removeAutoDebit(item.code);
        // Nothing retries a stopped one, so a payment it still owed is on you.
        const owed = stopped.last_error
          ? ` The debit due ${fullDate(stopped.next_due_on)} was never recorded, so add it by hand.`
          : "";
        showUndo(`Stopped ${item.name}.${owed}`, item.name, () => restoreAutoDebit(item.code));
      },
    });
  }

  function askRemoveBudget(budget) {
    setPending({
      title: "Remove this budget?",
      detail: `${budget.category} · limit ${bare(budget.limit)}. Your transactions are not touched — only the target goes.`,
      confirmLabel: "remove",
      run: async () => {
        await removeBudget(budget.code);
        // Budgets have no soft delete behind them, so this toast cannot offer
        // an undo. Setting it again is the recovery, and it is cheap.
        toast.show({ message: `Removed the ${budget.category} budget.`, tone: "warn" });
      },
    });
  }

  async function runPending() {
    setPending(null);
    try {
      await pending.run();
    } catch (failure) {
      toast.show({ message: failure.message, tone: "bad" });
    } finally {
      refresh();
    }
  }

  async function explain() {
    setExplaining(true);
    try {
      const result = await explainPeriod({ month });
      setCommentary(result);
    } catch (failure) {
      setCommentary({ commentary: failure.message, narrated: false });
    } finally {
      setExplaining(false);
    }
  }

  const isCurrentMonth = month === monthKey();

  return (
    <main className="scroll-thin relative z-10 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-6xl px-4 py-5">
        {/* Month control */}
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <div className="flex items-center border" style={{ borderColor: "var(--line)" }}>
            <button
              type="button"
              className="btn border-0"
              onClick={() => setMonth(shiftMonth(month, -1))}
              aria-label="Previous month"
            >
              ‹
            </button>
            <span className="display px-3 text-[15px]">{monthLabel(month)}</span>
            <button
              type="button"
              className="btn border-0"
              onClick={() => setMonth(shiftMonth(month, 1))}
              disabled={isCurrentMonth}
              style={{ opacity: isCurrentMonth ? 0.35 : 1 }}
              aria-label="Next month"
            >
              ›
            </button>
          </div>

          {!isCurrentMonth && (
            <button type="button" className="btn" onClick={() => setMonth(monthKey())}>
              this month
            </button>
          )}

          <button type="button" className="btn ml-auto" onClick={explain} disabled={explaining}>
            {explaining ? "reading…" : theme === "edgerunner" ? "run analysis" : "explain this month"}
          </button>
        </div>

        {error && (
          <div
            className="panel panel--ticked mb-4 px-3 py-2 text-[13px]"
            style={{ "--tick": "var(--pace-over)", color: "var(--pace-over)" }}
            role="alert"
          >
            {error.message}
          </div>
        )}

        {!overview && !error && (
          <p className="text-[14px]" style={{ color: "var(--faint)" }}>
            Adding up {monthLabel(month)}…
          </p>
        )}

        {overview && (
          <div className="space-y-3">
            <StatRow summary={overview.summary} comparison={overview.comparison} />

            {commentary && (
              <Card title="what happened" tick="var(--accent)">
                <p className="text-[14px]" style={{ whiteSpace: "pre-wrap" }}>
                  {commentary.commentary}
                </p>
                {commentary.narrated === false && (
                  <p className="data mt-2 text-[10px]" style={{ color: "var(--faint)" }}>
                    Written from the figures directly — the model was unavailable.
                  </p>
                )}
              </Card>
            )}

            <DailyChart summary={overview.summary} month={month} />

            <div className="grid gap-3 lg:grid-cols-2">
              <div className="space-y-3">
                <Classification summary={overview.summary} filter={filter} onFilter={setFilter} />
                <AutoDebits
                  items={overview.auto_debits ?? []}
                  onAdd={() => setAutoDebitEditor({ item: null })}
                  onEdit={(item) => setAutoDebitEditor({ item })}
                  onRemove={askRemoveAutoDebit}
                />
              </div>
              <div className="space-y-3">
                <Budgets
                  budgets={overview.budgets}
                  categories={overview.categories}
                  month={month}
                  onChanged={refresh}
                  onRemove={askRemoveBudget}
                />
                <Goal goal={overview.goal} summary={overview.summary} month={month} onChanged={refresh} />
                <Reports />
              </div>
            </div>

            <TransactionList
              rows={rows}
              loading={rowsLoading}
              search={search}
              onSearch={setSearch}
              filter={filter}
              onFilter={setFilter}
              categories={overview.categories}
              onEdit={(row) => setEditor({ row })}
              onDelete={askDeleteTransaction}
              onAdd={openNew}
            />

            <CategoryManager categories={overview.categories} onChanged={refresh} />
          </div>
        )}
      </div>

      {/* Bottom right, clear of the content column's scroll. It is the only way
          to record a transaction by hand now, so it stays put rather than
          living at the far end of a long page. */}
      <button
        type="button"
        className="fab fab--safe fixed bottom-5 right-5 z-40"
        onClick={openNew}
      >
        <span className="text-[18px] leading-none">+</span>
        <span className="hidden sm:inline">
          {theme === "edgerunner" ? "log entry" : "add transaction"}
        </span>
      </button>

      <TransactionDialog
        open={editor !== null}
        transaction={editor?.row ?? null}
        overview={overview}
        onClose={() => setEditor(null)}
        onSaved={onSaved}
      />

      {autoDebitEditor && overview && (
        <AutoDebitDialog
          item={autoDebitEditor.item}
          overview={overview}
          onClose={() => setAutoDebitEditor(null)}
          onSaved={onAutoDebitSaved}
        />
      )}

      <ConfirmDialog
        open={pending !== null}
        title={pending?.title}
        detail={pending?.detail}
        confirmLabel={pending?.confirmLabel}
        onConfirm={runPending}
        onCancel={() => setPending(null)}
      />
    </main>
  );
}
