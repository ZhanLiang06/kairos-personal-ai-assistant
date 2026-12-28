import { afterEach, expect, test, vi } from "vitest";

import { getMe, streamChat } from "./api.js";

afterEach(() => vi.unstubAllGlobals());

const answerWith = (body, init) => vi.stubGlobal("fetch", vi.fn(async () => new Response(body, init)));

test("a refused request carries the server's reason and status", async () => {
  answerWith('{"detail":"not_invited"}', { status: 403 });
  await expect(getMe()).rejects.toMatchObject({ message: "not_invited", status: 403 });
});

test("a server that cannot be reached is said in plain words", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Load failed"); }));
  await expect(getMe()).rejects.toMatchObject({ message: "couldn't reach the Kairos server", status: 0 });
});

test("chat frames are put together however the network cuts them", async () => {
  const bytes = new TextEncoder().encode('event: status\ndata: {"n":1}\n\ndata: broken\n\nevent: final\ndata: {"text":"café"}\n\n');
  const body = new ReadableStream({
    start(controller) {
      for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
      controller.close();
    },
  });
  answerWith(body);

  const frames = [];
  await streamChat({ message: "hi", onFrame: (name, data) => frames.push([name, data]) });
  expect(frames).toEqual([["status", { n: 1 }], ["final", { text: "café" }]]);
});
