import { useEffect, useRef } from "react";

/**
 * The modal a finance form opens in: scrim, panel, title and close button.
 *
 * Mounted only while open. It focuses the form's first input, closes on
 * Escape, and keeps Tab inside itself.
 */
export default function FormSheet({ title, note, tick, onClose, children }) {
  const dialogRef = useRef(null);

  useEffect(() => {
    const focus = requestAnimationFrame(() => dialogRef.current?.querySelector("form input")?.focus());
    return () => cancelAnimationFrame(focus);
  }, []);

  useEffect(() => {
    const onKey = (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
        return;
      }

      if (event.key !== "Tab") return;
      const focusable = dialogRef.current?.querySelectorAll(
        "button, input, select, textarea, [href]",
      );
      if (!focusable?.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-[70] flex items-end justify-center p-0 sm:items-center sm:p-4">
      <button
        type="button"
        aria-label="Close"
        onClick={onClose}
        className="absolute inset-0"
        style={{ background: "var(--scrim)", backdropFilter: "blur(3px)" }}
      />

      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="form-sheet-title"
        className="panel panel--ticked animate-rise scroll-thin safe-bottom relative max-h-[92dvh] w-full max-w-lg overflow-y-auto p-4 sm:p-5"
        style={{ "--tick": tick, boxShadow: "var(--shadow)" }}
      >
        <header className="mb-4 flex items-start justify-between gap-3">
          <div>
            <h2 id="form-sheet-title" className="display text-[20px]">
              {title}
            </h2>
            <p className="data mt-1 text-[10px]" style={{ color: "var(--faint)" }}>
              {note}
            </p>
          </div>
          <button type="button" className="btn btn--sm" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </header>

        {children}
      </div>
    </div>
  );
}

export function Field({ label, wide, hint, children }) {
  return (
    <label className={`flex flex-col gap-1.5 ${wide ? "sm:col-span-2" : ""}`}>
      <span className="label">{label}</span>
      {children}
      {hint && (
        <span className="data text-[10px]" style={{ color: "var(--faint)" }}>
          {hint}
        </span>
      )}
    </label>
  );
}
