import { useCallback, useEffect, useState } from "react";
import { getMe } from "./api.js";

/**
 * The signed-in account, loaded once at start-up.
 *
 * `status` is what the app shows:
 * - "loading": still asking.
 * - "ready": `me` is set. Terms may still need accepting (`me.terms_accepted`).
 * - "not_invited": a real sign-in, but no Kairos account and no invite.
 * - "signed_out": no sign-in reached the API.
 * - "unreachable": the API could not be reached at all. An expired Cloudflare
 *   session also lands here: Cloudflare answers with a redirect to its login
 *   page, which a cross-origin fetch cannot follow, so it looks like a
 *   network failure rather than a 401.
 */
export function useAccount() {
  const [state, setState] = useState({ status: "loading", me: null });

  const load = useCallback(() => {
    return getMe()
      .then((me) => setState({ status: "ready", me }))
      .catch((failure) => {
        if (failure.status === 403 && failure.message === "not_invited") {
          setState({ status: "not_invited", me: null });
        } else if (failure.status === 401) {
          setState({ status: "signed_out", me: null });
        } else {
          setState({ status: "unreachable", me: null });
        }
      });
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const setMe = useCallback((me) => setState({ status: "ready", me }), []);

  return { ...state, reload: load, setMe };
}
