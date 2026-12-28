/** First column is text, the rest are figures. Scrolls sideways on a phone. */
export default function Table({ head, rows, left = 1 }) {
  return (
    <div className="scroll-thin overflow-x-auto">
      <table className="w-full border-collapse text-[12px]">
        <thead>
          <tr>
            {head.map((title, index) => (
              <th
                key={title}
                scope="col"
                className={`whitespace-nowrap py-1.5 pr-4 last:pr-0 ${index < left ? "text-left" : "text-right"}`}
                style={{ borderBottom: "1px solid var(--line-strong)" }}
              >
                <span className="label">{title}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} className={row.fresh ? "animate-rise" : undefined} title={row.title}>
              {row.cells.map((cell, index) => (
                <td
                  key={head[index]}
                  className={`whitespace-nowrap py-1.5 pr-4 last:pr-0 ${index < left ? "text-left" : "data text-right text-[11px]"}`}
                  style={{ borderBottom: "1px solid var(--line)" }}
                >
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
