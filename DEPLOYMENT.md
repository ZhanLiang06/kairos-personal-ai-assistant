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

## Local Development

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
