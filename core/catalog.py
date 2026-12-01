"""Consultas de catálogo reutilizadas pelas páginas."""

from __future__ import annotations

from flask import current_app

from .supabase import public_client, user_client

PRODUCT_CARD_FIELDS = (
    "id, slug, name, price, stock, made_to_order, images, created_at, "
    "artisan:profiles!products_artisan_id_fkey(store_name, full_name, slug, city), "
    "category:categories(slug, name)"
)

SORTS = {
    "recentes": ("created_at", True, "Mais recentes"),
    "menor-preco": ("price", False, "Menor preço"),
    "maior-preco": ("price", True, "Maior preço"),
    "nome": ("name", False, "Nome (A–Z)"),
}


def categories() -> list[dict]:
    cache = current_app.extensions.setdefault("catalog_cache", {})
    if "categories" not in cache:
        result = public_client().table("categories").select("id, slug, name, description").order("sort_order").execute()
        cache["categories"] = result.data or []
    return cache["categories"]


def category_by_slug(slug: str) -> dict | None:
    return next((c for c in categories() if c["slug"] == slug), None)


def _sanitize_search(term: str) -> str:
    # Caracteres com significado na sintaxe de filtros do PostgREST
    return "".join(ch for ch in term if ch not in ",()*%\\:\"'").strip()[:80]


def search_products(
    *,
    query: str = "",
    category_id: int | None = None,
    artisan_id: str | None = None,
    sort: str = "recentes",
    page: int = 1,
    per_page: int | None = None,
    min_price=None,
    max_price=None,
    available_only: bool = False,
    exclude_id: str | None = None,
) -> tuple[list[dict], int]:
    per_page = per_page or current_app.config["PRODUCTS_PER_PAGE"]
    request = (
        public_client()
        .table("products")
        .select(PRODUCT_CARD_FIELDS, count="exact")
        .eq("status", "published")
    )
    or_groups = []
    term = _sanitize_search(query)
    if term:
        or_groups.append(f"name.ilike.*{term}*,description.ilike.*{term}*")
    if available_only:
        or_groups.append("stock.gt.0,made_to_order.is.true")
    if len(or_groups) == 1:
        request = request.or_(or_groups[0])
    elif or_groups:
        # Dois grupos "ou" combinados explicitamente com "e"
        combined = ",".join(f"or({group})" for group in or_groups)
        request.request.params = request.request.params.add("and", f"({combined})")
    if category_id:
        request = request.eq("category_id", category_id)
    if artisan_id:
        request = request.eq("artisan_id", artisan_id)
    if min_price is not None:
        request = request.gte("price", str(min_price))
    if max_price is not None:
        request = request.lte("price", str(max_price))
    if exclude_id:
        request = request.neq("id", exclude_id)

    column, desc, _ = SORTS.get(sort, SORTS["recentes"])
    request = request.order(column, desc=desc).order("id")
    start = (max(page, 1) - 1) * per_page
    result = request.range(start, start + per_page - 1).execute()
    return result.data or [], result.count or 0


def featured_products(limit: int = 8) -> list[dict]:
    result = (
        public_client()
        .table("products")
        .select(PRODUCT_CARD_FIELDS)
        .eq("status", "published")
        .order("featured", desc=True)
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
    )
    return result.data or []


def favorite_ids(user_id: str | None) -> set[str]:
    if not user_id:
        return set()
    result = user_client().table("favorites").select("product_id").eq("user_id", user_id).execute()
    return {row["product_id"] for row in result.data or []}


def ratings_for(product_ids: list[str]) -> dict[str, dict]:
    if not product_ids:
        return {}
    result = public_client().table("product_ratings").select("*").in_("product_id", product_ids).execute()
    return {row["product_id"]: row for row in result.data or []}
