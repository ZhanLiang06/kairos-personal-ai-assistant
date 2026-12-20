import { AccountStatusScreen, TermsGate } from "./components/AccessGate.jsx";
import TermsPage from "./pages/TermsPage.jsx";
import Workspace from "./Workspace.jsx";
import { useAccount } from "./lib/useAccount.js";
import { useRoute } from "./lib/router.js";
import { useTheme } from "./lib/useTheme.js";

/**
 * Who gets to see Kairos. Nothing that reads user data mounts until the
 * account is known and has accepted the current terms: before that, the API
 * would answer every request with 401 or 403 anyway.
 */
export default function App() {
  const theming = useTheme();
  const [path, navigate] = useRoute();
  const account = useAccount();

  // Readable by anyone, at any time: the terms shouldn't need an account.
  if (path === "/terms") return <TermsPage navigate={navigate} />;

  if (account.status !== "ready") {
    return <AccountStatusScreen status={account.status} onRetry={account.reload} />;
  }

  if (!account.me.terms_accepted) {
    return <TermsGate me={account.me} onAccepted={account.setMe} navigate={navigate} />;
  }

  return <Workspace {...theming} me={account.me} refreshMe={account.reload} path={path} navigate={navigate} />;
}
