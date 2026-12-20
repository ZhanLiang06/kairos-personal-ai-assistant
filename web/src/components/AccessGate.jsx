import { useState } from "react";

import { acceptTerms, signOutUrl } from "../lib/api.js";
import { routeLinkProps } from "../lib/router.js";
import { TermsText } from "../pages/TermsPage.jsx";

/**
 * What shows instead of Kairos until there is a signed-in account that has
 * accepted the current terms.
 */

function Card({ title, label, children }) {
  return (
    <main className="flex min-h-full w-full items-center justify-center px-4 py-10">
      <div className="atmosphere" aria-hidden="true" />
      <section className="panel animate-rise relative w-full max-w-xl p-6" style={{ boxShadow: "var(--shadow)" }}>
        <p className="label">{label}</p>
        <h1 className="display mt-1 text-[24px]">{title}</h1>
        <div className="mt-3">{children}</div>
      </section>
    </main>
  );
}

function Note({ children }) {
  return (
    <p className="text-[14px]" style={{ color: "var(--muted)" }}>
      {children}
    </p>
  );
}

export function AccountStatusScreen({ status, onRetry }) {
  if (status === "loading") {
    return (
      <Card label="kairos" title="Signing you in…">
        <Note>Checking who you are.</Note>
      </Card>
    );
  }

  if (status === "not_invited") {
    return (
      <Card label="access" title="You’re not invited yet">
        <Note>
          Kairos is invite-only. You&rsquo;re signed in, but this account doesn&rsquo;t have an
          invite. Ask the owner to add you, or sign out and use another email.
        </Note>
        {signOutUrl() && (
          <a href={signOutUrl()} className="btn btn--accent mt-4">
            sign out
          </a>
        )}
      </Card>
    );
  }

  if (status === "signed_out") {
    return (
      <Card label="access" title="You’re signed out">
        <Note>Your sign-in didn&rsquo;t reach Kairos. Reload to sign in again.</Note>
        <button type="button" className="btn btn--accent mt-4" onClick={() => window.location.reload()}>
          reload
        </button>
      </Card>
    );
  }

  return (
    <Card label="offline" title="Can’t reach Kairos">
      <Note>
        The server didn&rsquo;t answer. It may be offline, or your sign-in may have expired.
      </Note>
      <div className="mt-4 flex gap-2">
        <button type="button" className="btn btn--accent" onClick={onRetry}>
          try again
        </button>
        <button type="button" className="btn" onClick={() => window.location.reload()}>
          reload
        </button>
      </div>
    </Card>
  );
}

export function TermsGate({ me, onAccepted, navigate }) {
  const [agreed, setAgreed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  const accept = async () => {
    setSaving(true);
    setError(null);
    try {
      onAccepted(await acceptTerms(me.terms_version));
    } catch (failure) {
      setError(
        failure.status === 409
          ? "The terms changed while this page was open. Reload to read the new version."
          : `Couldn't save that: ${failure.message}`,
      );
      setSaving(false);
    }
  };

  return (
    <Card label={`terms · version ${me.terms_version}`} title={`Welcome, ${me.display_name}`}>
      <Note>Before you start, please read and accept the terms of use.</Note>

      <div
        className="scroll-thin mt-4 max-h-[45vh] overflow-y-auto border p-4"
        style={{ borderColor: "var(--line)", background: "var(--surface-2)" }}
      >
        <TermsText />
      </div>

      <label className="mt-4 flex cursor-pointer items-start gap-2 text-[14px]">
        <input
          type="checkbox"
          className="mt-1"
          checked={agreed}
          onChange={(event) => setAgreed(event.target.checked)}
        />
        <span>I have read and accept the terms of use.</span>
      </label>

      {error && (
        <p className="mt-3 text-[13px]" style={{ color: "var(--pace-over)" }}>
          {error}
        </p>
      )}

      <div className="mt-4 flex items-center justify-between gap-2">
        <a {...routeLinkProps("/terms", navigate)} className="data text-[11px]" style={{ color: "var(--faint)" }}>
          open as a page
        </a>
        <button type="button" className="btn btn--accent" disabled={!agreed || saving} onClick={accept}>
          {saving ? "saving…" : "accept and continue"}
        </button>
      </div>
    </Card>
  );
}
