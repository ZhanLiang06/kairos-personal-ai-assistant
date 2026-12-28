import { useEffect, useRef, useState } from "react";

import Card from "../../components/Card.jsx";
import { useToast } from "../../components/Toast.jsx";
import { getReportSettings, saveReportSettings, sendTestReport } from "../../lib/api.js";
import { shortDate } from "../../lib/format.js";

function OnOff({ label, value, onChange, disabled }) {
  return (
    <div className="flex items-center justify-between gap-3 py-2" style={{ borderBottom: "1px solid var(--line)" }}>
      <span className="text-[14px]">{label}</span>
      <div className="seg" role="group" aria-label={label} style={{ opacity: disabled ? 0.45 : 1 }}>
        <button type="button" aria-pressed={value} disabled={disabled} onClick={() => onChange(true)}>
          on
        </button>
        <button type="button" aria-pressed={!value} disabled={disabled} onClick={() => onChange(false)}>
          off
        </button>
      </div>
    </div>
  );
}

function lastSendLine(delivery) {
  if (!delivery) return "nothing sent yet";
  if (delivery.status === "sent") return `last sent ${shortDate(delivery.sent_at.slice(0, 10))}`;
  return `last attempt failed: ${delivery.error ?? "unknown error"}`;
}

/**
 * The weekly and monthly report emails. They are on by default for everyone;
 * this is where they are switched off, and where the email footer links to.
 */
export default function Reports() {
  const toast = useToast();
  const [settings, setSettings] = useState(null);
  const [error, setError] = useState(null);
  const [testing, setTesting] = useState(false);
  const rootRef = useRef(null);

  useEffect(() => {
    getReportSettings()
      .then(setSettings)
      .catch((failure) => setError(failure.message));
  }, []);

  // The email footer links to /finance#reports.
  useEffect(() => {
    if (settings && window.location.hash === "#reports") {
      rootRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [settings]);

  async function change(patch) {
    const previous = settings;
    setSettings({ ...settings, ...patch });
    try {
      setSettings(await saveReportSettings(patch));
    } catch (failure) {
      setSettings(previous);
      toast.show({ message: `Could not save: ${failure.message}`, tone: "bad" });
    }
  }

  async function test() {
    setTesting(true);
    try {
      const result = await sendTestReport();
      toast.show({ message: `Test report sent to ${result.sent_to}.`, tone: "good" });
    } catch (failure) {
      toast.show({ message: `Test not sent: ${failure.message}`, tone: "bad" });
    } finally {
      setTesting(false);
    }
  }

  const unavailable = settings && !settings.email_available;
  const off = settings && !settings.email_enabled;

  return (
    <div id="reports" ref={rootRef} style={{ scrollMarginTop: "1rem" }}>
      <Card
        title="report emails"
        tick="var(--accent)"
        note={
          settings
            ? `Weekly every Monday and monthly on the 1st, at 8am, to ${settings.email_to}. Drawn in your current skin, with a PDF attached.`
            : null
        }
      >
        {error && (
          <p className="text-[13px]" style={{ color: "var(--pace-over)" }}>
            {error}
          </p>
        )}
        {!settings && !error && (
          <p className="text-[13px]" style={{ color: "var(--faint)" }}>
            Loading…
          </p>
        )}
        {settings && (
          <>
            <OnOff label="email reports" value={settings.email_enabled} onChange={(value) => change({ email_enabled: value })} />
            <OnOff
              label="weekly report"
              value={settings.weekly_enabled}
              disabled={off}
              onChange={(value) => change({ weekly_enabled: value })}
            />
            <OnOff
              label="monthly report"
              value={settings.monthly_enabled}
              disabled={off}
              onChange={(value) => change({ monthly_enabled: value })}
            />

            <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
              <div className="data text-[11px]" style={{ color: "var(--faint)" }}>
                <div>weekly: {lastSendLine(settings.last.weekly)}</div>
                <div>monthly: {lastSendLine(settings.last.monthly)}</div>
              </div>
              <button type="button" className="btn btn--sm" onClick={test} disabled={testing || unavailable}>
                {testing ? "sending…" : "send test"}
              </button>
            </div>

            {unavailable && (
              <p className="mt-2 text-[12px]" style={{ color: "var(--pace-warn)" }}>
                Email isn&apos;t set up on the server yet, so nothing can be sent.
              </p>
            )}
          </>
        )}
      </Card>
    </div>
  );
}
