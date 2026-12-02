"""Painel da artesã/artesão: produtos, pedidos recebidos e perfil da loja."""

from __future__ import annotations

from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from postgrest.exceptions import APIError

from core import catalog
from core.auth import artisan_required, current_user, load_profile
from core.helpers import (
    NEXT_ITEM_STATUS,
    ORDER_STATUS,
    ImageError,
    delete_images,
    digits,
    error_message,
    parse_decimal,
    parse_int,
    parse_price,
    safe_next,
    unique_slug,
    upload_images,
)
from core.supabase import user_client

painel_bp = Blueprint("painel", __name__, url_prefix="/painel")

LOW_STOCK = 2


def _my_products(status: str | None = None) -> list[dict]:
    request_ = (
        user_client()
        .table("products")
        .select(
            "id, slug, name, price, stock, made_to_order, images, status, created_at, updated_at, "
            "category:categories(name)"
        )
        .eq("artisan_id", current_user()["id"])
    )
    if status:
        request_ = request_.eq("status", status)
    return request_.order("created_at", desc=True).execute().data or []


def _my_order_items(limit: int = 300) -> list[dict]:
    return (
        user_client()
        .table("order_items")
        .select(
            "id, order_id, product_name, product_slug, product_image, unit_price, quantity, line_total, "
            "made_to_order, status, created_at, "
            "order:orders(id, code, status, customer_name, customer_phone, customer_email, delivery_method, "
            "payment_method, notes, address_zip, address_street, address_number, address_complement, "
            "address_district, address_city, address_state, created_at)"
        )
        .eq("artisan_id", current_user()["id"])
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
        .data
        or []
    )


def _group_by_order(items: list[dict]) -> list[dict]:
    groups: OrderedDict[str, dict] = OrderedDict()
    for item in items:
        order = item.get("order") or {}
        group = groups.setdefault(order.get("id", item["order_id"]), {"order": order, "items": [], "total": Decimal(0)})
        group["items"].append(item)
        if item["status"] != "cancelled":
            group["total"] += Decimal(str(item["line_total"]))
    for group in groups.values():
        statuses = {i["status"] for i in group["items"]}
        group["needs_action"] = "pending" in statuses
        group["status"] = next(
            (s for s in ("pending", "confirmed", "shipped", "delivered") if s in statuses), "cancelled"
        )
    return list(groups.values())


# --------------------------------------------------------------------------- visão geral


@painel_bp.get("/")
@artisan_required
def dashboard():
    products = _my_products()
    items = _my_order_items()
    now = datetime.now(UTC)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    def created(item):
        return datetime.fromisoformat(item["created_at"].replace("Z", "+00:00"))

    active = [i for i in items if i["status"] != "cancelled"]
    stats = {
        "published": sum(1 for p in products if p["status"] == "published"),
        "total_products": len(products),
        "pending": len({i["order_id"] for i in items if i["status"] == "pending"}),
        "month_sales": sum((Decimal(str(i["line_total"])) for i in active if created(i) >= month_start), Decimal(0)),
        "month_units": sum(i["quantity"] for i in active if created(i) >= month_start),
        "last_30_orders": len({i["order_id"] for i in active if created(i) >= now - timedelta(days=30)}),
    }
    low_stock = [
        p for p in products if p["status"] == "published" and not p["made_to_order"] and p["stock"] <= LOW_STOCK
    ]
    return render_template(
        "painel/dashboard.html",
        stats=stats,
        recent_orders=_group_by_order(items)[:5],
        low_stock=low_stock[:6],
        has_products=bool(products),
    )


# --------------------------------------------------------------------------- produtos


@painel_bp.get("/produtos")
@artisan_required
def products():
    status = request.args.get("status")
    if status not in (None, "published", "draft", "archived"):
        status = None
    return render_template("painel/products.html", products=_my_products(status), status=status, low_stock=LOW_STOCK)


def _product_form_from_request() -> tuple[dict, dict]:
    f = request.form
    made_to_order = f.get("made_to_order") == "on"
    form = {
        "name": f.get("name", "").strip(),
        "description": f.get("description", "").strip(),
        "category_id": parse_int(f.get("category_id"), minimum=1),
        "price_raw": f.get("price", "").strip(),
        "price": parse_price(f.get("price")),
        "stock": parse_int(f.get("stock"), default=None, minimum=0, maximum=100000),
        "made_to_order": made_to_order,
        "production_days": parse_int(f.get("production_days"), default=None, minimum=1, maximum=120),
        "weight_g": parse_int(f.get("weight_g"), default=None, minimum=1, maximum=100000),
        "length_cm": parse_decimal(f.get("length_cm")),
        "width_cm": parse_decimal(f.get("width_cm")),
        "height_cm": parse_decimal(f.get("height_cm")),
        "status": f.get("status") if f.get("status") in ("published", "draft") else "published",
    }
    errors = {}
    if not 2 <= len(form["name"]) <= 120:
        errors["name"] = "Dê um nome à peça (2 a 120 caracteres)."
    if len(form["description"]) > 5000:
        errors["description"] = "A descrição pode ter até 5000 caracteres."
    if not form["category_id"] or not any(c["id"] == form["category_id"] for c in catalog.categories()):
        errors["category_id"] = "Escolha uma categoria."
    if form["price"] is None:
        errors["price"] = "Informe um preço válido, por exemplo 89,90."
    elif form["price"] >= 100000:
        errors["price"] = "Preço acima do permitido."
    if made_to_order:
        if not form["production_days"]:
            errors["production_days"] = "Informe o prazo de produção em dias (1 a 120)."
        form["stock"] = form["stock"] or 0
    elif form["stock"] is None:
        errors["stock"] = "Informe a quantidade em estoque."
    return form, errors


def _product_payload(form: dict) -> dict:
    def num(value):
        return None if value is None else float(value)

    return {
        "name": form["name"],
        "description": form["description"],
        "category_id": form["category_id"],
        "price": str(form["price"]),
        "stock": form["stock"] or 0,
        "made_to_order": form["made_to_order"],
        "production_days": form["production_days"] if form["made_to_order"] else None,
        "weight_g": form["weight_g"],
        "length_cm": num(form["length_cm"]),
        "width_cm": num(form["width_cm"]),
        "height_cm": num(form["height_cm"]),
        "status": form["status"],
    }


def _get_my_product(product_id: str) -> dict:
    try:
        result = (
            user_client()
            .table("products")
            .select("*")
            .eq("id", product_id)
            .eq("artisan_id", current_user()["id"])
            .maybe_single()
            .execute()
        )
    except APIError:
        abort(404)
    if not result or not result.data:
        abort(404)
    return result.data


@painel_bp.route("/produtos/novo", methods=["GET", "POST"])
@artisan_required
def product_new():
    form: dict = {"status": "published", "stock": 1}
    errors: dict = {}
    if request.method == "POST":
        form, errors = _product_form_from_request()
        files = [f for f in request.files.getlist("images") if f and f.filename]
        max_images = current_app.config["MAX_IMAGES_PER_PRODUCT"]
        if len(files) > max_images:
            errors["images"] = f"Envie no máximo {max_images} imagens."
        if not errors:
            user = current_user()
            client = user_client()
            uploaded: list[str] = []
            try:
                uploaded = upload_images(client, user["id"], files)
                payload = _product_payload(form) | {
                    "artisan_id": user["id"],
                    "slug": unique_slug(form["name"]),
                    "images": uploaded,
                }
                created = client.table("products").insert(payload).execute().data[0]
            except ImageError as error:
                delete_images(client, uploaded)
                errors["images"] = str(error)
            except APIError as error:
                delete_images(client, uploaded)
                flash(error_message(error, "Não foi possível salvar o produto."), "error")
            else:
                if created["status"] == "published":
                    flash("Produto publicado na vitrine!", "success")
                else:
                    flash("Rascunho salvo. Publique quando estiver pronto.", "success")
                return redirect(url_for("painel.products"))
        if errors:
            flash("Confira os campos destacados.", "error")
    return render_template(
        "painel/product_form.html",
        form=form,
        errors=errors,
        product=None,
        categories=catalog.categories(),
        max_images=current_app.config["MAX_IMAGES_PER_PRODUCT"],
    )


@painel_bp.route("/produtos/<product_id>/editar", methods=["GET", "POST"])
@artisan_required
def product_edit(product_id):
    product = _get_my_product(product_id)
    form = dict(product, price_raw=f"{Decimal(str(product['price'])):.2f}".replace(".", ","))
    errors: dict = {}
    if request.method == "POST":
        form, errors = _product_form_from_request()
        keep = [url for url in request.form.getlist("keep_images") if url in product["images"]]
        files = [f for f in request.files.getlist("images") if f and f.filename]
        max_images = current_app.config["MAX_IMAGES_PER_PRODUCT"]
        if len(keep) + len(files) > max_images:
            errors["images"] = f"Cada produto pode ter no máximo {max_images} imagens."
        if not errors:
            client = user_client()
            uploaded: list[str] = []
            try:
                uploaded = upload_images(client, current_user()["id"], files)
                payload = _product_payload(form) | {"images": keep + uploaded}
                client.table("products").update(payload).eq("id", product_id).execute()
            except ImageError as error:
                delete_images(client, uploaded)
                errors["images"] = str(error)
            except APIError as error:
                delete_images(client, uploaded)
                flash(error_message(error, "Não foi possível salvar as alterações."), "error")
            else:
                delete_images(client, [url for url in product["images"] if url not in keep])
                flash("Produto atualizado.", "success")
                return redirect(url_for("painel.products"))
        if errors:
            flash("Confira os campos destacados.", "error")
        form["images"] = product["images"]
    return render_template(
        "painel/product_form.html",
        form=form,
        errors=errors,
        product=product,
        categories=catalog.categories(),
        max_images=current_app.config["MAX_IMAGES_PER_PRODUCT"],
    )


@painel_bp.post("/produtos/<product_id>/status")
@artisan_required
def product_status(product_id):
    product = _get_my_product(product_id)
    status = request.form.get("status")
    if status not in ("published", "draft", "archived"):
        abort(400)
    try:
        user_client().table("products").update({"status": status}).eq("id", product["id"]).execute()
        labels = {"published": "publicado", "draft": "movido para rascunhos", "archived": "pausado"}
        flash(f'"{product["name"]}" foi {labels[status]}.', "success")
    except APIError as error:
        flash(error_message(error), "error")
    return redirect(safe_next("painel.products"))


@painel_bp.post("/produtos/<product_id>/excluir")
@artisan_required
def product_delete(product_id):
    product = _get_my_product(product_id)
    client = user_client()
    try:
        client.table("products").delete().eq("id", product["id"]).execute()
    except APIError as error:
        flash(error_message(error, "Não foi possível excluir o produto."), "error")
    else:
        delete_images(client, product["images"])
        flash(f'"{product["name"]}" foi excluído.', "success")
    return redirect(url_for("painel.products"))


# --------------------------------------------------------------------------- pedidos


@painel_bp.get("/pedidos")
@artisan_required
def orders():
    status = request.args.get("status")
    code = request.args.get("pedido", "").strip().upper()
    groups = _group_by_order(_my_order_items())
    if code:
        groups = [g for g in groups if g["order"].get("code") == code]
    elif status in ORDER_STATUS:
        groups = [g for g in groups if g["status"] == status]
    return render_template(
        "painel/orders.html",
        groups=groups,
        status=status,
        code=code,
        next_status=NEXT_ITEM_STATUS,
    )


@painel_bp.post("/pedidos/itens/<int:item_id>/status")
@artisan_required
def order_item_status(item_id):
    status = request.form.get("status", "")
    try:
        user_client().rpc("set_order_item_status", {"p_item_id": item_id, "p_status": status}).execute()
        flash("Status do pedido atualizado.", "success")
    except APIError as error:
        flash(error_message(error), "error")
    return redirect(safe_next("painel.orders"))


@painel_bp.post("/pedidos/<order_id>/status")
@artisan_required
def order_status_all(order_id):
    """Atualiza de uma vez todos os itens da artesã neste pedido."""
    status = request.form.get("status", "")
    items = [i for i in _my_order_items() if i["order_id"] == order_id]
    allowed = [i for i in items if any(s == status for s, _ in NEXT_ITEM_STATUS.get(i["status"], []))]
    if not allowed:
        flash("Nenhum item deste pedido pode receber esse status.", "info")
    client = user_client()
    for item in allowed:
        try:
            client.rpc("set_order_item_status", {"p_item_id": item["id"], "p_status": status}).execute()
        except APIError as error:
            flash(error_message(error), "error")
            break
    else:
        if allowed:
            flash("Pedido atualizado.", "success")
    return redirect(safe_next("painel.orders"))


# --------------------------------------------------------------------------- loja


@painel_bp.route("/loja", methods=["GET", "POST"])
@artisan_required
def store():
    user = current_user()
    client = user_client()
    profile = client.table("profiles").select("*").eq("id", user["id"]).single().execute().data
    errors: dict = {}
    form = profile
    if request.method == "POST":
        form = {
            **profile,
            "store_name": request.form.get("store_name", "").strip(),
            "full_name": request.form.get("full_name", "").strip(),
            "phone": request.form.get("phone", "").strip(),
            "city": request.form.get("city", "").strip(),
            "craft": request.form.get("craft", "").strip(),
            "bio": request.form.get("bio", "").strip(),
        }
        if len(form["store_name"]) < 2:
            errors["store_name"] = "Informe o nome da loja."
        if len(form["full_name"]) < 3:
            errors["full_name"] = "Informe seu nome."
        if len(digits(form["phone"])) < 10:
            errors["phone"] = "Informe um WhatsApp com DDD: é por ele que as clientes falam com você."
        if len(form["bio"]) > 1500:
            errors["bio"] = "A apresentação pode ter até 1500 caracteres."
        avatar = request.files.get("avatar")
        if not errors:
            uploaded: list[str] = []
            try:
                if avatar and avatar.filename:
                    uploaded = upload_images(client, user["id"], [avatar])
                payload = {k: form[k] for k in ("store_name", "full_name", "phone", "city", "craft", "bio")}
                if uploaded:
                    payload["avatar_url"] = uploaded[0]
                client.table("profiles").update(payload).eq("id", user["id"]).execute()
            except ImageError as error:
                errors["avatar"] = str(error)
            except APIError as error:
                delete_images(client, uploaded)
                flash(error_message(error), "error")
            else:
                if uploaded and profile.get("avatar_url"):
                    delete_images(client, [profile["avatar_url"]])
                load_profile()
                flash("Perfil da loja atualizado.", "success")
                return redirect(url_for("painel.store"))
        if errors:
            flash("Confira os campos destacados.", "error")
    return render_template("painel/store.html", form=form, errors=errors)
