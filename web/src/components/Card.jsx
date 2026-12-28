/** A titled panel. `tick` is the colour of the mark on its edge. */
export default function Card({ title, note, action, children, tick, className = "" }) {
  return (
    <section
      className={`panel ${tick ? "panel--ticked" : ""} p-4 ${className}`}
      style={tick ? { "--tick": tick } : undefined}
    >
      {(title || action) && (
        <header className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <h2 className="label">{title}</h2>
            {note && (
              <p className="mt-1 text-[12px]" style={{ color: "var(--faint)" }}>
                {note}
              </p>
            )}
          </div>
          {action}
        </header>
      )}
      {children}
    </section>
  );
}
