"""Errors a caller can show to the user as they are."""


class FinanceError(Exception):
    """Base class for them all."""


class UnknownAccountError(FinanceError):
    """The named account does not exist or is inactive."""


class UnknownCategoryError(FinanceError):
    """The named category does not exist or is inactive."""


class UnknownSubcategoryError(FinanceError):
    """The named subcategory does not exist under the given category."""
