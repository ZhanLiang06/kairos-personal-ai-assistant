"""
The account the current request belongs to.

A `ContextVar` works like a global variable that each request sees its own
copy of. The auth middleware sets it once per request, and code deep in
the finance service or an agent tool can ask who is calling without a
`user_id` being threaded through every function.

Starlette copies the context into the worker threads it runs sync code in,
and LangChain does the same for tool calls. A plain `ThreadPoolExecutor`
does not: wrap work sent to one with `contextvars.copy_context().run`.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from src.auth.users import User

_current_user: ContextVar[User | None] = ContextVar("kairos_current_user", default=None)


class NoCurrentUser(RuntimeError):
    """User data was reached outside a request that has an account."""


def current_user() -> User:
    """The calling user. Raises rather than guess, so user data fails closed."""
    user = _current_user.get()
    if user is None:
        raise NoCurrentUser("No user is set for this request.")
    return user


def current_user_or_none() -> User | None:
    return _current_user.get()


@contextmanager
def acting_as(user: User) -> Iterator[User]:
    """Run a block as `user`. For the middleware, scripts and tests."""
    token = _current_user.set(user)
    try:
        yield user
    finally:
        _current_user.reset(token)
