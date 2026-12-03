"""Páginas públicas: início, catálogo, produto, artesãs e institucional."""

from __future__ import annotations

import math

from flask import Blueprint, abort, current_app, redirect, render_template, request, url_for

from core import catalog
from core.auth import current_user
from core.helpers import parse_decimal, parse_int
from core.supabase import public_client, user_client

public_bp = Blueprint("public", __name__)

ARTISAN_FIELDS = "id, store_name, full_name, slug, city, craft, bio, avatar_url, phone, created_at"


@public_bp.get("/")
def home():
    products = catalog.featured_products(limit=8)
    artisans = (
        public_client()
        .table("profiles")
        .select("store_name, full_name, slug, city, craft, avatar_url, products(count)")
        .eq("role", "artisan")
        .order("created_at", desc=True)
        .limit(4)
        .execute()
        .data
        or []
    )
    user = current_user()
    return render_template(
        "public/home.html",
        products=products,
        artisans=artisans,
        categories=catalog.categories(),
        favorites=catalog.favorite_ids(user and user["id"]),
    )


@public_bp.get("/produtos")
def catalog_page():
    query = request.args.get("q", "").strip()
    category_slug = request.args.get("categoria", "")
    sort = request.args.get("ordem", "recentes")
    if sort not in catalog.SORTS:
        sort = "recentes"
    page = parse_int(request.args.get("pagina"), default=1, minimum=1)
    min_price = parse_decimal(request.args.get("min"))
    max_price = parse_decimal(request.args.get("max"))
    available_only = request.args.get("disponivel") == "1"

    category = catalog.category_by_slug(category_slug) if category_slug else None
    products, total = catalog.search_products(
        query=query,
        category_id=category["id"] if category else None,
        sort=sort,
        page=page,
        min_price=min_price,
        max_price=max_price,
        available_only=available_only,
    )
    per_page = current_app.config["PRODUCTS_PER_PAGE"]
    pages = max(math.ceil(total / per_page), 1)
    if page > pages and total:
        return redirect(url_for("public.catalog_page", **{**request.args.to_dict(), "pagina": pages}))

    user = current_user()
    return render_template(
        "public/catalog.html",
        products=products,
        total=total,
        page=page,
        pages=pages,
        query=query,
        category=category,
        categories=catalog.categories(),
        sort=sort,
        sorts=catalog.SORTS,
        min_price=min_price,
        max_price=max_price,
        available_only=available_only,
        favorites=catalog.favorite_ids(user and user["id"]),
    )


@public_bp.get("/categorias/<slug>")
def category_page(slug):
    if not catalog.category_by_slug(slug):
        abort(404)
    return redirect(url_for("public.catalog_page", categoria=slug))


@public_bp.get("/produtos/<slug>")
def product_page(slug):
    user = current_user()
    # O cliente do usuário permite à artesã pré-visualizar os próprios rascunhos
    client = user_client() if user else public_client()
    product = (
        client.table("products")
        .select(
            "*, artisan:profiles!products_artisan_id_fkey(" + ARTISAN_FIELDS + "), category:categories(id, slug, name)"
        )
        .eq("slug", slug)
        .maybe_single()
        .execute()
    )
    product = product.data if product else None
    if not product:
        abort(404)

    reviews = (
        public_client()
        .table("reviews")
        .select("id, user_id, author_name, rating, comment, verified_purchase, created_at")
        .eq("product_id", product["id"])
        .order("created_at", desc=True)
        .limit(30)
        .execute()
        .data
        or []
    )
    rating = catalog.ratings_for([product["id"]]).get(product["id"])

    related = []
    if product.get("category"):
        related, _ = catalog.search_products(
            category_id=product["category"]["id"], per_page=4, exclude_id=product["id"]
        )
    more_from_artisan, _ = catalog.search_products(
        artisan_id=product["artisan_id"], per_page=4, exclude_id=product["id"]
    )

    is_owner = bool(user and user["id"] == product["artisan_id"])
    already_reviewed = bool(user and any(r["user_id"] == user["id"] for r in reviews))
    return render_template(
        "public/product.html",
        product=product,
        artisan=product.get("artisan") or {},
        reviews=reviews,
        rating=rating,
        related=related,
        more_from_artisan=more_from_artisan,
        favorites=catalog.favorite_ids(user and user["id"]),
        is_owner=is_owner,
        can_review=bool(user and not is_owner and not already_reviewed),
        already_reviewed=already_reviewed,
    )


@public_bp.get("/artesas")
def artisans_page():
    term = "".join(ch for ch in request.args.get("q", "") if ch not in ",()*%\\:\"'").strip()[:60]
    request_ = (
        public_client()
        .table("profiles")
        .select("store_name, full_name, slug, city, craft, bio, avatar_url, products(count)")
        .eq("role", "artisan")
    )
    if term:
        request_ = request_.or_(
            f"store_name.ilike.*{term}*,full_name.ilike.*{term}*,craft.ilike.*{term}*,city.ilike.*{term}*"
        )
    artisans = request_.order("store_name").execute().data or []
    return render_template("public/artisans.html", artisans=artisans, query=term)


@public_bp.get("/artesas/<slug>")
def artisan_page(slug):
    artisan = (
        public_client()
        .table("profiles")
        .select(ARTISAN_FIELDS)
        .eq("slug", slug)
        .eq("role", "artisan")
        .maybe_single()
        .execute()
    )
    artisan = artisan.data if artisan else None
    if not artisan:
        abort(404)
    page = parse_int(request.args.get("pagina"), default=1, minimum=1)
    products, total = catalog.search_products(artisan_id=artisan["id"], page=page, per_page=24)
    user = current_user()
    return render_template(
        "public/artisan.html",
        artisan=artisan,
        products=products,
        total=total,
        page=page,
        pages=max(math.ceil(total / 24), 1),
        favorites=catalog.favorite_ids(user and user["id"]),
    )


@public_bp.get("/sobre")
def about():
    return render_template("public/about.html")


@public_bp.get("/como-funciona")
def how_it_works():
    return render_template("public/how_it_works.html")


# Endereços antigos do site continuam funcionando
LEGACY_REDIRECTS = {
    "home": "public.home",
    "inicio": "public.home",
    "catalogo": "public.catalog_page",
    "explorar_produtos": "public.catalog_page",
    "sabores_sertao": "public.catalog_page",
    "artesas_produtores": "public.artisans_page",
    "sobre_nos": "public.about",
    "carrinho_compras": "shop.cart_page",
    "produtos_favoritos": "account.favorites",
    "meus_pedidos": "account.orders",
    "cadastrar_login": "account.login",
    "painel_produtores": "painel.dashboard",
    "cadastro_peca": "painel.product_new",
}


@public_bp.get("/<legacy>")
def legacy_redirect(legacy):
    endpoint = LEGACY_REDIRECTS.get(legacy.removesuffix(".html"))
    if not endpoint:
        abort(404)
    return redirect(url_for(endpoint), code=301)
