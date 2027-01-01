import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import Composer from "./Composer.jsx";

/** Stands in for the browser's speech recognition, which jsdom doesn't have. */
class FakeRecognition {
  static latest = null;

  constructor() {
    FakeRecognition.latest = this;
    this.start = vi.fn();
    this.stop = vi.fn();
    this.abort = vi.fn();
  }

  hear(...parts) {
    act(() => this.onresult({ results: parts.map((transcript) => [{ transcript }]) }));
  }

  fail(error) {
    act(() => {
      this.onerror({ error });
      this.onend();
    });
  }

  end() {
    act(() => this.onend());
  }
}

beforeEach(() => {
  window.matchMedia = () => ({ matches: false });
  vi.stubGlobal("webkitSpeechRecognition", FakeRecognition);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

const onSubmit = vi.fn();
const onError = vi.fn();

function Box({ first = "", running = false }) {
  const [draft, setDraft] = useState(first);
  return (
    <Composer
      value={draft}
      onChange={setDraft}
      onSubmit={() => {
        onSubmit(draft);
        setDraft("");
      }}
      onError={onError}
      running={running}
    />
  );
}

const mic = () => screen.queryByRole("button", { name: "Speak your message" });
const field = () => screen.getByRole("textbox");
const isListening = () => mic().getAttribute("aria-pressed") === "true";

/** Press the mic and return the recognition it started. */
function speak() {
  fireEvent.click(mic());
  return FakeRecognition.latest;
}

test("the mic is hidden when the browser can't recognise speech", () => {
  vi.unstubAllGlobals();
  render(<Box />);
  expect(mic()).toBeNull();
});

test("what is heard follows what was typed, and is not sent by itself", () => {
  render(<Box first="lunch " />);
  const recognition = speak();
  expect(recognition.start).toHaveBeenCalledOnce();
  expect(isListening()).toBe(true);

  recognition.hear("twelve");
  recognition.hear("twelve ringgit", " at the cafe");
  expect(field().value).toBe("lunch twelve ringgit at the cafe");

  recognition.end();
  expect(isListening()).toBe(false);
  expect(onSubmit).not.toHaveBeenCalled();
});

test("pressing the mic again stops listening but keeps the last words", () => {
  render(<Box />);
  const recognition = speak();
  fireEvent.click(mic());
  expect(recognition.stop).toHaveBeenCalledOnce();
  expect(isListening()).toBe(false);

  recognition.hear("lunch twelve");
  expect(field().value).toBe("lunch twelve");
});

test("words that arrive after sending don't refill the box", () => {
  render(<Box />);
  const recognition = speak();
  recognition.hear("lunch twelve");
  fireEvent.keyDown(field(), { key: "Enter" });
  expect(onSubmit).toHaveBeenCalledWith("lunch twelve");
  expect(recognition.abort).toHaveBeenCalledOnce();

  recognition.hear("lunch twelve ringgit");
  expect(field().value).toBe("");
});

test("Enter while a reply is being written keeps listening", () => {
  render(<Box running />);
  const recognition = speak();
  recognition.hear("dinner");
  fireEvent.keyDown(field(), { key: "Enter" });
  recognition.hear("dinner twenty");
  expect(field().value).toBe("dinner twenty");
  expect(isListening()).toBe(true);
  expect(onSubmit).not.toHaveBeenCalled();
});

test("typing takes over from the mic", () => {
  render(<Box />);
  const recognition = speak();
  recognition.hear("lunch twelve");
  fireEvent.change(field(), { target: { value: "lunch 13" } });
  recognition.hear("lunch twelve ringgit");
  expect(field().value).toBe("lunch 13");
  expect(isListening()).toBe(false);
});

test("a refused microphone is explained", () => {
  render(<Box />);
  speak().fail("not-allowed");
  expect(onError).toHaveBeenLastCalledWith(expect.stringContaining("microphone is blocked"));
  expect(isListening()).toBe(false);
});

test("the microphone is released when the box goes away", () => {
  const { unmount } = render(<Box />);
  const recognition = speak();
  unmount();
  expect(recognition.abort).toHaveBeenCalledOnce();
});
