import { fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { renderApp } from "../testing.jsx";
import { getOverview } from "./api.js";
import { useOverview, useRefresh } from "./queries.js";

vi.mock("./api.js");

function Month() {
  const { data } = useOverview("2026-12");
  const refresh = useRefresh();
  return <button onClick={() => refresh("finance")}>{data ?? "loading"}</button>;
}

test("a change during the first load is not lost", async () => {
  let answerFirst;
  getOverview.mockReturnValueOnce(new Promise((resolve) => { answerFirst = resolve; }));
  getOverview.mockResolvedValueOnce("after the change");

  renderApp(<Month />);
  fireEvent.click(screen.getByText("loading"));
  await waitFor(() => expect(getOverview).toHaveBeenCalledTimes(2));
  answerFirst("before the change");

  expect(await screen.findByText("after the change")).toBeTruthy();
});
