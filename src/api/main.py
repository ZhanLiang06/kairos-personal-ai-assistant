import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.api.account import router as account_router
from src.api.attachments import router as attachment_router
from src.api.calendar import router as calendar_router
from src.api.conversations import router as conversations_router
from src.api.finance import router as finance_router
from src.api.integrations import router as integrations_router
from src.api.live import ChangeNotifyMiddleware
from src.api.live import router as live_router
from src.api.reports import router as reports_router
from src.api.usage import router as usage_router
from src.auth.middleware import AuthMiddleware

# Library loggers stay at WARNING. Kairos's own report progress, never what
# people wrote: data/logs is shared, while each chat belongs to one user.
logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("src").setLevel(logging.INFO)

# The frontend is a separate Vite build deployed to Cloudflare Pages, so this
# app serves JSON only. 5173 is the Vite dev server; 4173 is `vite preview`.
ALLOWED_ORIGINS = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:4173",
    "http://localhost:4173",
    "https://kairos.zhanliang.dev",
    # Old domain, kept while it still serves the previous build. Remove once
    # it is retired in Cloudflare.
    "https://bojiakpui-xyz-student-web-app.me",
    "https://www.bojiakpui-xyz-student-web-app.me",
]

app = FastAPI(title="Personal Assistance with AI Agents", description="An API for personal assistance using AI agents.")

# Innermost: it needs the user the auth middleware sets, and it announces a
# write to the user's other devices once the response has gone out.
app.add_middleware(ChangeNotifyMiddleware)

# Added before CORS, so it sits inside CORS: its 401 and 403 answers then still
# carry CORS headers and the frontend can read them.
app.add_middleware(AuthMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    # PUT and DELETE are needed by the finance dashboard's CRUD calls.
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    # X-Kairos-Client tags a write with the tab that made it (src/live.py).
    allow_headers=["Content-Type", "X-Kairos-Client"],
)

# Nothing is created at start-up. The accounts database sets itself up on
# first use (src/auth/users.py), and each user's finance and conversation
# databases on that user's first request (src/userspace.py).

app.include_router(account_router)
# Before the finance router, so /api/finance/reports never meets a finance path parameter.
app.include_router(reports_router)
app.include_router(finance_router)
app.include_router(calendar_router)
app.include_router(conversations_router)
app.include_router(attachment_router)
app.include_router(integrations_router)
app.include_router(live_router)
app.include_router(usage_router)


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "Personal Assistance with AI Agents"}
