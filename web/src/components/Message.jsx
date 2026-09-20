import { useMemo } from "react";
import DOMPurify from "dompurify";
import { marked } from "marked";

marked.setOptions({ breaks: true, gfm: true });

/**
 * The images on a user turn, plus what the assistant read off them.
 *
 * The transcription is shown rather than hidden for the same reason the run
 * trace is: when the agent files a receipt under the wrong total, the way to
 * notice is to see what it read.
 */
function Attachments({ images }) {
  if (!images || images.length === 0) return null;

  return (
    <div className="mt-1.5 flex flex-col items-end gap-1.5">
      <ul className="flex flex-wrap justify-end gap-1.5">
        {images.map((image) => (
          <li key={image.id}>
            <a href={image.url} target="_blank" rel="noreferrer" title={image.name}>
              <img
                src={image.url}
                alt={image.fields?.summary || image.name || "Attached image"}
                className="h-24 w-24 rounded object-cover"
                style={{ border: "1px solid var(--line)" }}
              />
            </a>
          </li>
        ))}
      </ul>

      {images.some((image) => image.digest) && (
        <details className="max-w-[80%]">
          <summary className="label cursor-pointer" style={{ color: "var(--muted)" }}>
            what kairos read
          </summary>
          {images
            .filter((image) => image.digest)
            .map((image) => (
              <div key={image.id} className="mt-1.5">
                {image.fields?.total && (
                  <p className="data text-[11px]" style={{ color: "var(--muted)" }}>
                    {image.kind} · {image.fields.merchant ?? "unknown"} ·{" "}
                    {image.fields.currency ?? ""} {image.fields.total}
                    {image.fields.occurred_on ? ` · ${image.fields.occurred_on}` : ""}
                  </p>
                )}
                <pre
                  className="scroll-thin data mt-1 max-h-56 overflow-auto whitespace-pre-wrap rounded p-2 text-[11px]"
                  style={{ background: "var(--surface-2)", color: "var(--muted)" }}
                >
                  {image.digest}
                </pre>
              </div>
            ))}
        </details>
      )}
    </div>
  );
}

export default function Message({ role, text, images }) {
  const html = useMemo(
    () => (role === "assistant" ? DOMPurify.sanitize(marked.parse(text || "")) : null),
    [role, text],
  );

  if (role === "user") {
    return (
      <div className="animate-rise flex flex-col items-end">
        {/* An image can be the whole message, so the bubble is only drawn
            when there are words to put in it. */}
        {text && (
          <p
            className="panel max-w-[80%] px-3.5 py-2.5 text-[15px]"
            style={{ background: "var(--surface-2)" }}
          >
            {text}
          </p>
        )}
        <Attachments images={images} />
      </div>
    );
  }

  if (role === "error") {
    return (
      <div
        className="panel panel--ticked animate-rise px-3.5 py-2.5 text-[14px]"
        style={{ "--tick": "var(--pace-over)", color: "var(--pace-over)" }}
        role="alert"
      >
        {text}
      </div>
    );
  }

  // An assistant turn with no text yet is a run still in flight. The trace
  // below it is already reporting, so this stays empty rather than showing a
  // placeholder that competes with it.
  if (!text) return null;

  return (
    <div className="animate-rise">
      <div className="prose-kairos text-[15px]" dangerouslySetInnerHTML={{ __html: html }} />
    </div>
  );
}
