import { routeLinkProps } from "../lib/router.js";

/**
 * The terms every user accepts before using Kairos.
 *
 * DRAFT, written for the owner to review and edit before inviting anyone.
 * It is plain-language and not legal advice.
 *
 * When the text changes in a way people should agree to again, change
 * TERMS_VERSION in src/auth/terms.py, and the date below to match. Everyone
 * is then asked to accept again on their next visit.
 */
export const TERMS_TEXT_VERSION = "2027-01-01";

export function TermsText() {
  return (
    <div className="prose-kairos text-[14px]" style={{ color: "var(--muted)" }}>
      <p>
        Kairos is a personal project, run by its owner from their own computer and offered to a
        small number of invited people. By using it you agree to the following.
      </p>

      <h3 className="label mt-5">What Kairos is</h3>
      <ul>
        <li>An AI assistant for chat, personal finance records and, if you connect it, your Google Calendar.</li>
        <li>
          It is provided as is, without any guarantee that it is available, correct or fit for any
          purpose. It may change, pause or shut down at any time.
        </li>
      </ul>

      <h3 className="label mt-5">Your data</h3>
      <ul>
        <li>
          Your chats, the images you send, and your finance records are stored in a folder of your
          own on the owner&rsquo;s computer. Other users cannot see them.
        </li>
        <li>
          The owner administers that computer and can technically access the files on it. They will
          only do so to keep Kairos running, to fix a problem you report, or when you ask.
        </li>
        <li>
          Kairos keeps a usage record of each AI request: whose it was, when, what it was for
          (chat, image, title or finance report), which conversation it belonged to, the model,
          how much text it processed, how long it took, its estimated cost and whether it failed. The
          owner can see this at any time, live, to keep track of costs. It never includes what you
          wrote or what the assistant replied. It is stored separately from your folder.
        </li>
        <li>
          Your data is not sold or shared with anyone, except for the AI processing and report
          emails described below.
        </li>
        <li>You can ask the owner to delete your account and everything in your folder at any time.</li>
      </ul>

      <h3 className="label mt-5">AI processing</h3>
      <ul>
        <li>
          Your messages and images are sent to Google&rsquo;s Gemini API to produce replies, and
          Google&rsquo;s own terms apply to that processing.
        </li>
        <li>
          The microphone button is optional. Your browser turns your speech into text, and some
          browsers send the audio to their maker, such as Google or Apple, to do it. Kairos never
          receives the audio, only the words in the message you send.
        </li>
        <li>
          Replies can be wrong. Check any amount, date or event the assistant records for you.
          Nothing Kairos says is financial, legal or medical advice.
        </li>
      </ul>

      <h3 className="label mt-5">Google Calendar</h3>
      <ul>
        <li>Connecting a calendar is optional.</li>
        <li>
          If you connect it, Kairos can read, create, change and delete events on it when you ask
          the assistant to. You can disconnect it at any time from the account menu, and remove
          Kairos from your Google Account settings.
        </li>
      </ul>

      <h3 className="label mt-5">Report emails</h3>
      <ul>
        <li>
          Kairos emails you a weekly report every Monday and a monthly report on the 1st, about
          your own spending. They are on by default and only go to the email address you sign in
          with. You can turn them off at any time on the Finance page, or from the link in every
          email.
        </li>
        <li>
          Reports are sent from the owner&rsquo;s own Gmail account, so Google handles them and a
          copy of each one stays in the owner&rsquo;s Sent folder. The owner will only open those
          copies for the reasons given under &ldquo;Your data&rdquo;, and will delete them if you
          ask.
        </li>
        <li>
          The short summary and analysis in each report are written by Google&rsquo;s
          Gemini model from your figures for that period.
        </li>
        <li>No report is sent for a period with no transactions.</li>
      </ul>

      <h3 className="label mt-5">Using it fairly</h3>
      <ul>
        <li>Don&rsquo;t use Kairos for anything illegal, or to store other people&rsquo;s private data without their permission.</li>
        <li>Don&rsquo;t try to reach other users&rsquo; data or to break the service.</li>
        <li>The owner can switch off any account, at any time.</li>
      </ul>

      <h3 className="label mt-5">Changes</h3>
      <ul>
        <li>
          If these terms change, you&rsquo;ll be asked to accept the new version before continuing.
        </li>
      </ul>
    </div>
  );
}

/** /terms, readable at any time, signed in or not. */
export default function TermsPage({ navigate }) {
  return (
    <main className="scroll-thin mx-auto w-full max-w-2xl overflow-y-auto px-4 py-10">
      <div className="panel p-6">
        <p className="label">version {TERMS_TEXT_VERSION}</p>
        <h1 className="display mt-1 text-[26px]">Terms of use</h1>
        <div className="mt-4">
          <TermsText />
        </div>
        <div className="mt-6">
          <a {...routeLinkProps("/", navigate)} className="btn btn--sm">
            ← back to kairos
          </a>
        </div>
      </div>
    </main>
  );
}
