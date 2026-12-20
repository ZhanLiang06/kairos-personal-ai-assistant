import { useEffect, useRef, useState } from "react";

import { signOutUrl } from "../lib/api.js";
import { routeLinkProps } from "../lib/router.js";

/**
 * Who is signed in, in the header. With more than one person using Kairos,
 * which account you are in is worth a glance, on a shared laptop especially.
 */
export default function AccountMenu({ me, navigate, onDisconnectCalendar }) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);

  useEffect(() => {
    if (!open) return;

    const onPointer = (event) => {
      if (!rootRef.current?.contains(event.target)) setOpen(false);
    };
    const onKey = (event) => {
      if (event.key === "Escape") setOpen(false);
    };

    document.addEventListener("pointerdown", onPointer);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const initial = (me.display_name || me.email || "?").slice(0, 1).toUpperCase();
  const calendar = me.capabilities?.calendar;

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        className="btn btn--sm"
        aria-haspopup="true"
        aria-expanded={open}
        aria-label={`Account: ${me.email}`}
        onClick={() => setOpen((value) => !value)}
      >
        {initial}
      </button>

      {open && (
        // Position inline: `.panel` sets position: relative, and as an unlayered
        // rule it beats Tailwind's `absolute`, which would push the header open.
        <div
          className="panel animate-rise right-0 top-full z-40 mt-2 w-64 p-3"
          style={{ position: "absolute", boxShadow: "var(--shadow)" }}
        >
          <p className="label">{me.role === "owner" ? "owner" : "signed in"}</p>
          <p className="mt-1 truncate text-[14px]" title={me.email}>
            {me.email}
          </p>

          <div className="mt-3 border-t pt-3" style={{ borderColor: "var(--line)" }}>
            <p className="label">google calendar</p>
            <div className="mt-1 flex items-center justify-between gap-2">
              <span className="data text-[11px]" style={{ color: calendar ? "var(--pace-good)" : "var(--faint)" }}>
                {calendar ? "connected" : "not connected"}
              </span>
              {calendar && (
                <button
                  type="button"
                  className="btn btn--sm"
                  onClick={() => {
                    setOpen(false);
                    onDisconnectCalendar();
                  }}
                >
                  disconnect
                </button>
              )}
            </div>
          </div>

          <div
            className="mt-3 flex items-center justify-between gap-2 border-t pt-3"
            style={{ borderColor: "var(--line)" }}
          >
            <a
              {...routeLinkProps("/terms", navigate)}
              className="data text-[11px]"
              style={{ color: "var(--faint)" }}
              onClickCapture={() => setOpen(false)}
            >
              terms of use
            </a>
            {signOutUrl() && (
              <a href={signOutUrl()} className="btn btn--sm">
                sign out
              </a>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
