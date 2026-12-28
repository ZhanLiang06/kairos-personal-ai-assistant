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

// Controls take their metrics from .control in base.css rather than from inline
// styles, so they keep one height whichever skin is on.
export const Input = ({ className = "", ...props }) => (
  <input {...props} className={`control ${className}`} />
);
export const Select = ({ className = "", ...props }) => (
  <select {...props} className={`control ${className}`} />
);
