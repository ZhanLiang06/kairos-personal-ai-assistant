# Deployment

This project uses a local-first deployment model:

- Frontend: Cloudflare Workers static assets, built from `web/` with Vite
- Backend: local FastAPI server, JSON only
- Public frontend domain: `https://kairos.zhanliang.dev`
- Public API domain: `https://kairos-api.zhanliang.dev`
  (one level under `zhanliang.dev`, so the free Universal SSL certificate
  covers it; `api.kairos.zhanliang.dev` would need Advanced Certificate Manager)
- Backend exposure: Cloudflare named tunnel to `http://localhost:8000`
- Browser authentication: Cloudflare Access
- Streaming: Server-Sent Events (SSE)

## Request Flow

```text
Browser
-> Cloudflare Workers frontend (static build of web/)
-> kairos-api.zhanliang.dev
-> Cloudflare Access
-> Cloudflare Tunnel
-> local FastAPI
-> local agent
```

## Cloudflare Workers (frontend)

The frontend is a static Vite build served by Cloudflare Workers static assets,
deployed from GitHub with Workers Builds. `web/wrangler.jsonc` tells Wrangler to
upload `web/dist`; there is no Worker script. Settings for **Create application
→ From Git repository**:

| Setting | Value |
| --- | --- |
| Project name | `kairos` (must match `name` in `web/wrangler.jsonc`) |
| Build command | `npm ci && npm run build` |
| Deploy command | `npx wrangler deploy` |
| Path (Advanced settings) | `/web` |

### Build variable

Set this under **Settings → Build → Variables and secrets** (a build variable,
not a runtime one):

```text
VITE_API_BASE_URL = https://kairos-api.zhanliang.dev
```

It is baked in at build time, so changing it requires a redeploy. The app also
falls back to that same URL if the variable is missing, and uses relative paths
when served from localhost.

### SPA routing

`/finance` is a client-side route. `web/wrangler.jsonc` sets
`not_found_handling` to `single-page-application`, so any path that is not a
file is served `index.html` and a hard refresh on `/finance` does not 404.

Do not add a `_redirects` file with `/* /index.html 200` (the old Pages
setup). Workers rejects that rule as an infinite loop and the deploy fails.

## Cloudflare Tunnel

Unchanged. The named tunnel routes only the API subdomain to FastAPI:

```text
kairos-api.zhanliang.dev -> http://localhost:8000
```

The frontend subdomain is served by the Workers frontend:

```text
kairos.zhanliang.dev -> Cloudflare Workers (kairos)
```

## Cloudflare Access And CORS

Unchanged. The API is behind Access, and the browser sends credentialed JSON
cross-origin, so it preflights:

```text
OPTIONS /chat/stream
```

Access must allow preflight through:

```text
Bypass OPTIONS requests to origin: ON
```

FastAPI then answers with the CORS headers from `ALLOWED_ORIGINS` in
`src/api/main.py`. That list now includes the Vite dev ports (5173, 4173) and
no longer includes `:8000`, because FastAPI no longer serves any HTML.

## Accounts And Users

Kairos is invite-only, with one owner. Every request is checked twice: Cloudflare
Access decides who reaches the API at all, then FastAPI verifies the signed token
Access attaches (`Cf-Access-Jwt-Assertion`) and maps it to a Kairos account. The
plain `Cf-Access-Authenticated-User-Email` header is never trusted.

Each account's data lives in `data/users/<account id>/`. Accounts, invites and
logins are in `data/app.sqlite3`.

### Settings in `.env`

```text
KAIROS_OWNER_EMAIL=you@gmail.com
CF_ACCESS_TEAM_DOMAIN=<team>.cloudflareaccess.com
CF_ACCESS_AUD=<AUD tag>
```

- **Team domain:** Zero Trust dashboard → Settings → Custom Pages (or the
  login page URL): `https://<team>.cloudflareaccess.com`.
- **AUD tag:** Zero Trust → Access → Applications → the API application →
  Overview → *Application Audience (AUD) Tag*.

Without these two, every request through the tunnel is refused with 401.

### Inviting someone

1. Add their email to the Access application's policy, so they can reach the API.
2. `uv run python -m scripts.invite_user them@gmail.com`, so Kairos gives them
   an account on first sign-in.
3. If they will connect a calendar: Google Cloud Console → Google Auth Platform →
   Audience → Test users → add their Gmail.

On first sign-in they accept the terms (`/terms`; version in `src/auth/terms.py`).
`invite_user.py them@gmail.com --revoke` switches an account off; their folder
stays on disk. `invite_user.py --list` shows invites and accounts.

### Google Calendar, per user

Each user connects their own calendar from the home page. That needs a Google
OAuth client of type **Web application** (the old Desktop client cannot do it):

- Authorized redirect URIs:
  `https://kairos-api.zhanliang.dev/api/integrations/google/callback` and
  `http://localhost:8000/api/integrations/google/callback`
- Save its JSON and set `GOOGLE_OAUTH_WEB_CLIENT_SECRETS_PATH` to it.

While the Google app's publishing status is *Testing*, only listed test users
can connect, and their connection expires after 7 days; Kairos then shows
Connect again. Lifting that needs Google's verification of the
`calendar.events` scope.

### Moving existing data (once)

Before accounts, everything was in shared files in `data/`. To move it into the
owner's folder:

1. Stop the backend (and anything else with `data/` files open, such as DB Browser).
2. `uv run python -m scripts.migrate_to_multiuser --dry-run` and read the list.
3. `uv run python -m scripts.migrate_to_multiuser --display-name <your name>`.
   It backs up first, to `data/backup-<timestamp>/`.
4. Start the backend and check your threads, ledger and calendar.
5. Deploy the frontend. The backend goes first: the old frontend still works
   against it, but the new frontend needs `/api/me`.

## Local Development

Set `KAIROS_DEV_USER_EMAIL` in `.env` to sign in as that email on localhost.
It only applies to requests whose `Host` is localhost or 127.0.0.1 and carry no
Cloudflare token. Tunnel traffic also arrives from 127.0.0.1 (cloudflared runs on
this PC), so the check is on `Host`, never the client address.

Two processes. The API:

```powershell
uv run uvicorn src.api.main:app --reload --host 127.0.0.1 --port 8000
```

The frontend:

```powershell
npm install --prefix web
npm run dev --prefix web
```

Then open `http://localhost:5173`. Vite proxies `/api`, `/chat`,
`/conversations`, and `/health` to FastAPI, so there is no CORS in development.
`/finance` is deliberately not proxied — it is a page route, while the finance
JSON lives under `/api/finance`.

## Live updates between devices

Each open tab keeps one `GET /api/events` stream (server-sent events). After any
write (a transaction, a budget, a renamed thread, a chat run) the API tells the
user's other tabs which topic changed, and they refetch it. A heartbeat goes out
every 20 seconds so Cloudflare does not close the idle stream. Tabs also
refetch when they come back into view, which covers phones that drop the
stream in the background.

The change bus lives in the API process's memory (`src/api/live.py`), so run
uvicorn as **one worker**. More than one worker would need a shared broker such
as Redis pub/sub instead. The CORS config allows the `X-Kairos-Client` header,
which marks the tab that made a write.

To check the production bundle locally:

```powershell
npm run build --prefix web
npm run preview --prefix web
```

## Verification Checklist

Frontend:

```powershell
curl.exe -L -I https://kairos.zhanliang.dev/
```

Expected: `Content-Type: text/html`.

SPA route:

```powershell
curl.exe -L -I https://kairos.zhanliang.dev/finance
```

Expected: `200` and `Content-Type: text/html` — not a 404. A 404 here means
the `not_found_handling` setting in `web/wrangler.jsonc` is missing.

CORS preflight:

```powershell
curl.exe -i -X OPTIONS https://kairos-api.zhanliang.dev/chat/stream `
  -H "Origin: https://kairos.zhanliang.dev" `
  -H "Access-Control-Request-Method: POST" `
  -H "Access-Control-Request-Headers: content-type"
```

Expected:

```text
Access-Control-Allow-Origin: https://kairos.zhanliang.dev
Access-Control-Allow-Credentials: true
```

Finally, open the frontend and send a message. If Access asks for login,
authenticate against the API domain first:

```text
https://kairos-api.zhanliang.dev/health
```
