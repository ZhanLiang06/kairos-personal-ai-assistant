import { useEffect, useRef, useState } from "react";

import { FILE_PICKER_ACCEPT } from "../lib/attachments.js";
import { useSpeechInput } from "../lib/useSpeechInput.js";

// On a phone the on-screen keyboard has no Shift+Enter, so Enter has to be the
// newline and the send button the way to send. "No fine pointer" is the test,
// not screen width: a small laptop window still has a keyboard.
const touchKeyboard = () =>
  typeof window !== "undefined" && window.matchMedia("(pointer: coarse)").matches &&
  !window.matchMedia("(any-pointer: fine)").matches;

function MicIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      <rect x="5.5" y="1.5" width="5" height="8" rx="2.5" />
      <path d="M3 7.5a5 5 0 0 0 10 0M8 12.5v2" strokeLinecap="round" />
    </svg>
  );
}

export default function Composer({
  value,
  onChange,
  onSubmit,
  onStop,
  running,
  theme,
  autoFocus,
  fieldRef: externalRef,
  attachments = [],
  onAttachFiles,
  onRemoveAttachment,
  onError,
}) {
  const internalRef = useRef(null);
  // The page reaches in to focus this when Enter is pressed anywhere else.
  const fieldRef = externalRef ?? internalRef;
  const pickerRef = useRef(null);

  // Nested drag events fire enter/leave constantly as the pointer crosses
  // children, so the highlight counts them instead of toggling on each one.
  const dragDepth = useRef(0);
  const [dragging, setDragging] = useState(false);

  const speech = useSpeechInput();

  // Grow with the text, up to a point, then scroll.
  useEffect(() => {
    const field = fieldRef.current;
    if (!field) return;
    field.style.height = "auto";
    field.style.height = `${Math.min(field.scrollHeight, 180)}px`;
  }, [value]);

  useEffect(() => {
    if (autoFocus) fieldRef.current?.focus();
  }, [autoFocus]);

  const canSend = value.trim() !== "" || attachments.length > 0;

  function submit() {
    // Nothing would be sent, so keep listening.
    if (running || !canSend) return;
    // Words that arrive after sending would refill the emptied field.
    speech.cancel();
    onSubmit();
  }

  function toggleSpeech() {
    if (speech.listening) {
      speech.stop();
      return;
    }

    onError?.(null);
    const typed = value.trimEnd();
    speech.start({
      onText: (heard) => onChange(typed ? `${typed} ${heard}` : heard),
      onError,
    });
    // So Enter sends what was said instead of pressing the mic again. Not on a
    // phone, where focus would bring up the keyboard.
    if (!touchKeyboard()) fieldRef.current?.focus();
  }

  function handleKeyDown(event) {
    // isComposing: Enter that confirms an IME candidate (pinyin, kana) is not
    // a send.
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && !touchKeyboard()) {
      event.preventDefault();
      submit();
    }
  }

  function handlePaste(event) {
    // One handler covers Ctrl+V, Cmd+V and a mobile long-press paste: they all
    // arrive here with the image on clipboardData.
    const files = Array.from(event.clipboardData?.files ?? []);
    const images = files.filter((file) => file.type.startsWith("image/"));
    if (images.length === 0) return;

    // Only swallow the paste once there is an image in it, so pasting text
    // alongside an image still drops the text into the field.
    event.preventDefault();
    onAttachFiles?.(images);
  }

  function handleDrop(event) {
    event.preventDefault();
    dragDepth.current = 0;
    setDragging(false);

    const files = Array.from(event.dataTransfer?.files ?? []);
    if (files.length > 0) onAttachFiles?.(files);
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
      onDragEnter={(event) => {
        event.preventDefault();
        dragDepth.current += 1;
        setDragging(true);
      }}
      onDragOver={(event) => event.preventDefault()}
      onDragLeave={() => {
        dragDepth.current = Math.max(0, dragDepth.current - 1);
        if (dragDepth.current === 0) setDragging(false);
      }}
      onDrop={handleDrop}
      className="panel panel--ticked p-2"
      style={{
        "--tick": "var(--accent)",
        borderColor: dragging ? "var(--accent)" : undefined,
      }}
    >
      {attachments.length > 0 && (
        <ul className="mb-2 flex flex-wrap gap-2 px-1" aria-label="Attached images">
          {attachments.map((attachment) => (
            <li key={attachment.id} className="relative">
              <img
                src={attachment.previewUrl}
                alt={attachment.name}
                className="h-16 w-16 rounded object-cover"
                style={{ border: "1px solid var(--line)" }}
              />
              <button
                type="button"
                onClick={() => onRemoveAttachment?.(attachment.id)}
                aria-label={`Remove ${attachment.name}`}
                className="absolute -right-1.5 -top-1.5 flex h-5 w-5 items-center justify-center rounded-full text-[11px] leading-none"
                style={{
                  background: "var(--surface-2)",
                  border: "1px solid var(--line-strong)",
                  color: "var(--text)",
                }}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}

      <div className="flex items-end gap-2">
        <input
          ref={pickerRef}
          type="file"
          accept={FILE_PICKER_ACCEPT}
          multiple
          className="hidden"
          onChange={(event) => {
            const files = Array.from(event.target.files ?? []);
            if (files.length > 0) onAttachFiles?.(files);
            // Reset, or picking the same file twice in a row does nothing.
            event.target.value = "";
          }}
        />
        <button
          type="button"
          onClick={() => pickerRef.current?.click()}
          className="btn shrink-0"
          aria-label="Attach an image"
          title="Attach an image"
        >
          +
        </button>

        {speech.supported && (
          <button
            type="button"
            onClick={toggleSpeech}
            className={`btn shrink-0 ${speech.listening ? "btn--accent" : ""}`}
            aria-label="Speak your message"
            aria-pressed={speech.listening}
            title={speech.listening ? "Stop listening" : "Speak your message"}
          >
            <MicIcon />
          </button>
        )}

        <textarea
          ref={fieldRef}
          rows={1}
          value={value}
          onChange={(event) => {
            // Typing takes over, or the next words heard would undo it.
            speech.cancel();
            onChange(event.target.value);
          }}
          onKeyDown={handleKeyDown}
          onPaste={handlePaste}
          placeholder={
            dragging
              ? "drop the image here…"
              : speech.listening
                ? "listening…"
                : theme === "edgerunner"
                  ? "talk to kairos…"
                  : "ask kairos…"
          }
          aria-label="Message"
          enterKeyHint="enter"
          className="field-touch scroll-thin flex-1 resize-none bg-transparent px-2 py-2 text-[15px] outline-none"
          style={{ color: "var(--text)" }}
        />

        {running ? (
          <button type="button" onClick={onStop} className="btn shrink-0">
            stop
          </button>
        ) : (
          <button
            type="submit"
            className="btn btn--accent shrink-0"
            disabled={!canSend}
            style={{ opacity: canSend ? 1 : 0.45 }}
          >
            send
          </button>
        )}
      </div>
    </form>
  );
}
