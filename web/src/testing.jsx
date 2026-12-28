import { QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";

import { ToastProvider } from "./components/Toast.jsx";
import { createQueryClient } from "./lib/queries.js";

/** Render for a test, inside everything main.jsx puts around the app. */
export function renderApp(ui) {
  return render(
    <QueryClientProvider client={createQueryClient()}>
      <ToastProvider>{ui}</ToastProvider>
    </QueryClientProvider>,
  );
}
