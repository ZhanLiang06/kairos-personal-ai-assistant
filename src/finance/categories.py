"""
Spending categories and their subcategories.

They are switched off rather than deleted, because past transactions still
refer to them.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from src.finance.codes import next_code
from src.finance.database import finance_db
from src.finance.errors import FinanceError, UnknownCategoryError, UnknownSubcategoryError
from src.finance.unset import UNSET, Unset


@dataclass(frozen=True)
class Category:
    id: int
    code: str | None
    name: str
    emoji: str | None
    is_active: bool


@dataclass(frozen=True)
class Subcategory:
    id: int
    code: str | None
    category: str
    name: str
    is_active: bool


# --- Reading --------------------------------------------------------


def _category(row: sqlite3.Row) -> Category:
    return Category(
        id=row["id"],
        code=row["code"],
        name=row["name"],
        emoji=row["emoji"],
        is_active=bool(row["is_active"]),
    )


def _read_category(connection: sqlite3.Connection, category_id: int) -> Category:
    return _category(connection.execute("SELECT * FROM categories WHERE id = ?", (category_id,)).fetchone())


def list_categories(
    include_inactive: bool = False,
    db_path: str | Path | None = None,
) -> list[Category]:
    """Return categories, active-only unless asked otherwise."""
    where = "" if include_inactive else "WHERE is_active = 1"

    with finance_db(db_path) as connection:
        rows = connection.execute(f"SELECT * FROM categories {where} ORDER BY name").fetchall()

    return [_category(row) for row in rows]


_SUBCATEGORY_SELECT = """
    SELECT s.id, s.code, c.name AS category, s.name, s.is_active
    FROM subcategories s
    JOIN categories c ON c.id = s.category_id
"""


def _subcategory(row: sqlite3.Row) -> Subcategory:
    return Subcategory(
        id=row["id"],
        code=row["code"],
        category=row["category"],
        name=row["name"],
        is_active=bool(row["is_active"]),
    )


def _read_subcategory(connection: sqlite3.Connection, subcategory_id: int) -> Subcategory:
    return _subcategory(
        connection.execute(f"{_SUBCATEGORY_SELECT} WHERE s.id = ?", (subcategory_id,)).fetchone()
    )


def list_subcategories(
    category: str | None = None,
    include_inactive: bool = False,
    db_path: str | Path | None = None,
) -> list[Subcategory]:
    """Return subcategories, optionally restricted to one category."""
    conditions: list[str] = []
    parameters: list[str] = []

    if not include_inactive:
        conditions.append("s.is_active = 1")

    if category is not None:
        conditions.append("c.name = ?")
        parameters.append(category.strip())

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    with finance_db(db_path) as connection:
        rows = connection.execute(
            f"{_SUBCATEGORY_SELECT} {where} ORDER BY c.name, s.name", parameters
        ).fetchall()

    return [_subcategory(row) for row in rows]


# --- Finding one by name --------------------------------------------


def lookup_category_id(
    connection: sqlite3.Connection,
    name: str,
    include_inactive: bool = False,
) -> int:
    """
    The id of a category. The error lists the ones there are.

    Renaming passes `include_inactive`, so that a category can be corrected
    before it is brought back. Names are unique across both kinds.
    """
    active = "" if include_inactive else "AND is_active = 1"
    row = connection.execute(
        f"SELECT id FROM categories WHERE name = ? {active}", (name.strip(),)
    ).fetchone()

    if row is None:
        available = connection.execute(
            f"SELECT name FROM categories WHERE true {active} ORDER BY name"
        ).fetchall()
        raise UnknownCategoryError(
            f"Unknown {'' if include_inactive else 'or inactive '}category {name!r}. "
            f"Available: {', '.join(item['name'] for item in available) or 'none'}."
        )

    return row["id"]


def lookup_subcategory_id(
    connection: sqlite3.Connection,
    category_id: int,
    category_name: str,
    name: str,
    include_inactive: bool = False,
) -> int:
    """The id of a subcategory under a category. The error lists the ones there are."""
    active = "" if include_inactive else "AND is_active = 1"
    row = connection.execute(
        f"SELECT id FROM subcategories WHERE category_id = ? AND name = ? {active}",
        (category_id, name.strip()),
    ).fetchone()

    if row is None:
        available = connection.execute(
            f"SELECT name FROM subcategories WHERE category_id = ? {active} ORDER BY name",
            (category_id,),
        ).fetchall()
        raise UnknownSubcategoryError(
            f"Unknown {'' if include_inactive else 'or inactive '}subcategory {name!r} under {category_name!r}. "
            f"Available: {', '.join(item['name'] for item in available) or 'none'}."
        )

    return row["id"]


# --- Changing -------------------------------------------------------


def _clean_name(name: str, kind: str) -> str:
    clean_name = name.strip()
    if not clean_name:
        raise FinanceError(f"{kind} name cannot be empty.")
    return clean_name


def add_category(
    name: str,
    emoji: str | None = None,
    db_path: str | Path | None = None,
) -> Category:
    """Create a category. Names are unique case-insensitively."""
    clean_name = _clean_name(name, "Category")

    with finance_db(db_path) as connection:
        try:
            row = connection.execute(
                "INSERT INTO categories (code, name, emoji) VALUES (?, ?, ?) RETURNING *",
                (next_code(connection, "categories"), clean_name, (emoji or "").strip() or None),
            ).fetchone()
        except sqlite3.IntegrityError as error:
            raise FinanceError(f"A category named {clean_name!r} already exists.") from error

    return _category(row)


def add_subcategory(
    category: str,
    name: str,
    db_path: str | Path | None = None,
) -> Subcategory:
    """Create a subcategory under an existing active category."""
    clean_name = _clean_name(name, "Subcategory")

    with finance_db(db_path) as connection:
        category_id = lookup_category_id(connection, category)

        try:
            cursor = connection.execute(
                "INSERT INTO subcategories (code, category_id, name) VALUES (?, ?, ?)",
                (next_code(connection, "subcategories"), category_id, clean_name),
            )
        except sqlite3.IntegrityError as error:
            raise FinanceError(f"{clean_name!r} already exists under {category!r}.") from error

        return _read_subcategory(connection, cursor.lastrowid)


def update_category(
    name: str,
    new_name: str | None = None,
    emoji: str | None | Unset = UNSET,
    db_path: str | Path | None = None,
) -> Category:
    """
    Rename a category and/or change its emoji.

    Renaming is safe and is the right way to fix a typo: transactions
    reference a category by id, so every past transaction follows the new
    name automatically. Deactivating the old one and creating a
    replacement would instead split the history permanently, which is
    what the Money Manager import had to clean up by hand.

    A rename that only changes capitalisation is allowed, because
    `categories.name` is `COLLATE NOCASE UNIQUE` and the row is matching
    itself. Renaming onto a *different* existing category is rejected;
    merging two categories is a separate operation that would have to
    decide what happens to both sets of transactions.

    Passing None for `emoji` clears it; omitting it leaves it alone. The
    design code never changes: it identifies the record, not its label.
    """
    with finance_db(db_path) as connection:
        category_id = lookup_category_id(connection, name, include_inactive=True)

        if new_name is not None:
            clean_name = _clean_name(new_name, "Category")

            clash = connection.execute(
                "SELECT name FROM categories WHERE name = ? AND id != ?",
                (clean_name, category_id),
            ).fetchone()

            if clash is not None:
                raise FinanceError(
                    f"A different category is already named {clash['name']!r}. "
                    "Rename that one first, or move the transactions across "
                    "individually; categories cannot be merged automatically."
                )

            connection.execute(
                "UPDATE categories SET name = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
                (clean_name, category_id),
            )

        if not isinstance(emoji, Unset):
            connection.execute(
                "UPDATE categories SET emoji = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
                ((emoji or "").strip() or None, category_id),
            )

        return _read_category(connection, category_id)


def update_subcategory(
    category: str,
    name: str,
    new_name: str,
    db_path: str | Path | None = None,
) -> Subcategory:
    """
    Rename a subcategory within its existing category.

    There is deliberately no way to move a subcategory to a different
    parent. Transactions store `category_id` and `subcategory_id`
    independently, so reparenting would leave historical rows pointing at
    a subcategory that no longer belongs to their category, and every
    past report would start contradicting itself.
    """
    clean_name = _clean_name(new_name, "Subcategory")

    with finance_db(db_path) as connection:
        category_id = lookup_category_id(connection, category, include_inactive=True)
        subcategory_id = lookup_subcategory_id(
            connection, category_id, category, name, include_inactive=True
        )

        clash = connection.execute(
            "SELECT name FROM subcategories WHERE category_id = ? AND name = ? AND id != ?",
            (category_id, clean_name, subcategory_id),
        ).fetchone()

        if clash is not None:
            raise FinanceError(f"{category} already has a different subcategory named {clash['name']!r}.")

        connection.execute(
            "UPDATE subcategories SET name = ?, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
            (clean_name, subcategory_id),
        )
        return _read_subcategory(connection, subcategory_id)


def deactivate_category(name: str, db_path: str | Path | None = None) -> Category:
    """Switch a category off, and its subcategories with it."""
    with finance_db(db_path) as connection:
        category_id = lookup_category_id(connection, name)
        connection.execute(
            "UPDATE categories SET is_active = 0, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
            (category_id,),
        )
        # Subcategories of an inactive category cannot be selected either.
        connection.execute(
            "UPDATE subcategories SET is_active = 0, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE category_id = ?",
            (category_id,),
        )
        return _read_category(connection, category_id)


def deactivate_subcategory(
    category: str,
    name: str,
    db_path: str | Path | None = None,
) -> Subcategory:
    """Switch a subcategory off."""
    with finance_db(db_path) as connection:
        category_id = lookup_category_id(connection, category)
        subcategory_id = lookup_subcategory_id(connection, category_id, category, name)
        connection.execute(
            "UPDATE subcategories SET is_active = 0, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
            (subcategory_id,),
        )
        return _read_subcategory(connection, subcategory_id)
