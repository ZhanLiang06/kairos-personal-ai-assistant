"""The events a chat run sends to the browser, one after another."""

from typing import Any


def status_event(code: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"event": "status", "data": {"code": code, "message": message, **extra}}


def final_event(reply: str) -> dict[str, Any]:
    return {"event": "final", "data": {"reply": reply}}


def error_event(message: str, detail: str) -> dict[str, Any]:
    return {"event": "error", "data": {"message": message, "detail": detail}}
