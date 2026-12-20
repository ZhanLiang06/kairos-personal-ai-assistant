"""
The signed-in user's own account: who they are, and accepting the terms.

Both routes are reachable before the terms are accepted (see
`src/auth/middleware.py`), because the frontend needs them to show and
record that acceptance.
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from src.auth.context import current_user
from src.auth.terms import TERMS_VERSION
from src.auth.users import User, accept_terms
from src.capabilities import capabilities_for

router = APIRouter(prefix="/api/me", tags=["account"])


class MeResponse(BaseModel):
    id: str
    email: str
    display_name: str
    role: str
    terms_version: str
    terms_accepted: bool
    # Which features this user has: finance, notes, todos, calendar.
    capabilities: dict[str, bool]


class AcceptTermsRequest(BaseModel):
    version: str


def me_response(user: User) -> MeResponse:
    return MeResponse(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        terms_version=TERMS_VERSION,
        terms_accepted=user.terms_version == TERMS_VERSION,
        capabilities=capabilities_for(user).as_dict(),
    )


@router.get("", response_model=MeResponse)
def me() -> MeResponse:
    return me_response(current_user())


@router.post("/terms", response_model=MeResponse)
def accept_current_terms(request: AcceptTermsRequest) -> MeResponse:
    # The client names the version it showed. If the terms changed while the
    # page was open, the user agreed to text that is no longer current.
    if request.version != TERMS_VERSION:
        raise HTTPException(status_code=409, detail="terms_changed")

    user = accept_terms(current_user().id, TERMS_VERSION)
    if user is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    return me_response(user)
