"""Telling "leave this field alone" (UNSET) apart from "clear it" (None)."""


class Unset:
    def __repr__(self) -> str:
        return "UNSET"


UNSET = Unset()


def updated_text(supplied: str | None | Unset, current: str | None) -> str | None:
    """UNSET keeps the stored text; None or blank clears it."""
    if isinstance(supplied, Unset):
        return current
    return (supplied or "").strip() or None
