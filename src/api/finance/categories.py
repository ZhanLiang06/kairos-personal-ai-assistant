"""Routes for categories, subcategories and accounts."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from src.api.finance.common import RecordResponse
from src.finance import accounts, categories

router = APIRouter()


class CategoryResponse(RecordResponse):
    code: str | None
    name: str
    emoji: str | None
    is_active: bool


class SubcategoryResponse(RecordResponse):
    code: str | None
    category: str
    name: str
    is_active: bool


class AccountResponse(RecordResponse):
    code: str | None
    name: str
    is_active: bool


class CategoryCreateRequest(BaseModel):
    name: str = Field(min_length=1)
    emoji: str | None = None


class SubcategoryCreateRequest(BaseModel):
    category: str = Field(min_length=1)
    name: str = Field(min_length=1)


class CategoryUpdateRequest(BaseModel):
    """
    Rename a category and/or change its emoji.

    Omitting `emoji` leaves it alone; sending null clears it. Both fields
    optional so a caller can change either independently.
    """

    new_name: str | None = Field(default=None, min_length=1)
    emoji: str | None = None


class SubcategoryUpdateRequest(BaseModel):
    new_name: str = Field(min_length=1)


class AccountCreateRequest(BaseModel):
    name: str = Field(min_length=1)


@router.get("/categories", response_model=list[CategoryResponse])
def get_categories(include_inactive: bool = False) -> list[CategoryResponse]:
    return [
        CategoryResponse.model_validate(item)
        for item in categories.list_categories(include_inactive=include_inactive)
    ]


@router.post("/categories", response_model=CategoryResponse, status_code=201)
def create_category(request: CategoryCreateRequest) -> CategoryResponse:
    created = categories.add_category(request.name, emoji=request.emoji)

    return CategoryResponse.model_validate(created)


@router.patch("/categories/{name}", response_model=CategoryResponse)
def edit_category(name: str, request: CategoryUpdateRequest) -> CategoryResponse:
    """
    Rename a category or change its emoji.

    Renaming updates every past transaction's label at once, because
    transactions reference the category by id.
    """
    supplied = request.model_dump(exclude_unset=True)

    updated = categories.update_category(
        name,
        new_name=supplied.get("new_name"),
        **({"emoji": supplied["emoji"]} if "emoji" in supplied else {}),
    )

    return CategoryResponse.model_validate(updated)


@router.delete("/categories/{name}", response_model=CategoryResponse)
def deactivate_category(name: str) -> CategoryResponse:
    """Soft delete. Historical transactions keep their category."""
    removed = categories.deactivate_category(name)

    return CategoryResponse.model_validate(removed)


@router.get("/subcategories", response_model=list[SubcategoryResponse])
def get_subcategories(
    category: str | None = None,
    include_inactive: bool = False,
) -> list[SubcategoryResponse]:
    return [
        SubcategoryResponse.model_validate(item)
        for item in categories.list_subcategories(
            category=category, include_inactive=include_inactive
        )
    ]


@router.post("/subcategories", response_model=SubcategoryResponse, status_code=201)
def create_subcategory(request: SubcategoryCreateRequest) -> SubcategoryResponse:
    created = categories.add_subcategory(request.category, request.name)

    return SubcategoryResponse.model_validate(created)


@router.patch(
    "/subcategories/{category}/{name}", response_model=SubcategoryResponse
)
def edit_subcategory(
    category: str, name: str, request: SubcategoryUpdateRequest
) -> SubcategoryResponse:
    """
    Rename a subcategory within its existing category.

    A subcategory cannot be moved to a different parent; see the service
    layer for why that would corrupt historical rows.
    """
    updated = categories.update_subcategory(category, name, request.new_name)

    return SubcategoryResponse.model_validate(updated)


@router.get("/accounts", response_model=list[AccountResponse])
def get_accounts(include_inactive: bool = False) -> list[AccountResponse]:
    return [
        AccountResponse.model_validate(item)
        for item in accounts.list_accounts(include_inactive=include_inactive)
    ]


@router.post("/accounts", response_model=AccountResponse, status_code=201)
def create_account(request: AccountCreateRequest) -> AccountResponse:
    created = accounts.add_account(request.name)

    return AccountResponse.model_validate(created)
