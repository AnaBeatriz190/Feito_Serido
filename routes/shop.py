"""Compra: carrinho, favoritos, avaliações, checkout e acompanhamento de pedidos."""

from __future__ import annotations

from decimal import Decimal

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from postgrest.exceptions import APIError

from core import cart
from core.auth import current_user, login_required
from core.helpers import (
    BR_STATES,
    DELIVERY_METHODS,
    PAYMENT_METHODS,
    back_url,
    digits,
    error_message,
    parse_int,
    whatsapp_link,
)
from core.supabase import public_client, user_client
from routes.mercadopago_demo import (
    MERCADOPAGO_TEST_PAYMENT,
    MERCADOPAGO_TEST_PAYMENT_LABEL,
    TestAccessTokenMissing,
    TestPreferenceUnavailable,
    TestReturnUrlUnavailable,
    create_test_checkout,
    staging_checkout_enabled,
)

shop_bp = Blueprint("shop", __name__)

CART_PRODUCT_FIELDS = (
    "id, slug, name, price, stock, made_to_order, production_days, images, status, artisan_id, "
    "artisan:profiles!products_artisan_id_fkey(store_name, full_name, slug, city, phone)"
)


def _wants_json() -> bool:
    return request.headers.get("X-Requested-With") == "fetch"


def _fetch_product(product_id: str) -> dict | None:
    try:
        result = (
            public_client()
            .table("products")
            .select("id, name, stock, made_to_order, status, artisan_id")
            .eq("id", product_id)
            .eq("status", "published")
            .maybe_single()
            .execute()
        )
    except APIError:
        return None
    return result.data if result else None


def build_cart() -> dict:
    """Junta o carrinho da sessão com os dados atuais do banco (preço, estoque)."""
    entries = cart.items()
    lines, warnings = [], []
    if entries:
        products = (
            public_client().table("products").select(CART_PRODUCT_FIELDS).in_("id", list(entries)).execute().data or []
        )
        by_id = {p["id"]: p for p in products}
        for product_id, requested in entries.items():
            qty = requested
            product = by_id.get(product_id)
            if not product or product["status"] != "published":
                cart.remove(product_id)
                warnings.append("Um produto saiu da vitrine e foi removido do seu carrinho.")
                continue
            if not product["made_to_order"]:
                if product["stock"] <= 0:
                    cart.remove(product_id)
                    warnings.append(f'"{product["name"]}" esgotou e foi removido do carrinho.')
                    continue
                if qty > product["stock"]:
                    qty = product["stock"]
                    cart.set_quantity(product_id, qty)
                    warnings.append(f'Ajustamos "{product["name"]}" para {qty} unidade(s), o estoque disponível.')
            price = Decimal(str(product["price"]))
            lines.append({"product": product, "quantity": qty, "line_total": price * qty})

    # Agrupa por artesã: cada loja confirma e entrega a sua parte do pedido
    groups: dict[str, dict] = {}
    for line in lines:
        artisan = line["product"].get("artisan") or {}
        group = groups.setdefault(
            line["product"]["artisan_id"], {"artisan": artisan, "lines": [], "subtotal": Decimal(0)}
        )
        group["lines"].append(line)
        group["subtotal"] += line["line_total"]

    subtotal = sum((line["line_total"] for line in lines), Decimal(0))
    return {
        "lines": lines,
        "groups": list(groups.values()),
        "subtotal": subtotal,
        "count": sum(line["quantity"] for line in lines),
        "warnings": list(dict.fromkeys(warnings)),
    }


# --------------------------------------------------------------------------- carrinho


@shop_bp.get("/carrinho")
def cart_page():
    data = build_cart()
    for warning in data["warnings"]:
        flash(warning, "info")
    return render_template("shop/cart.html", cart=data)


@shop_bp.post("/carrinho/adicionar")
def cart_add():
    product_id = request.form.get("product_id", "")
    quantity = parse_int(request.form.get("quantity"), default=1, minimum=1, maximum=99)
    product = _fetch_product(product_id)
    user = current_user()

    if not product:
        message, ok = "Este produto não está mais disponível.", False
    elif user and product["artisan_id"] == user["id"]:
        message, ok = "Este produto é da sua loja.", False
    elif not product["made_to_order"] and product["stock"] <= 0:
        message, ok = "Produto esgotado no momento.", False
    else:
        limit = None if product["made_to_order"] else product["stock"]
        before = cart.items().get(product_id, 0)
        after = cart.add(product_id, quantity, limit=limit)
        if after == before:
            message, ok = f'Você já tem todo o estoque disponível de "{product["name"]}" no carrinho.', False
        else:
            message, ok = f'"{product["name"]}" foi adicionado ao carrinho.', True

    if _wants_json():
        return jsonify(ok=ok, message=message, cart_count=cart.count()), (200 if ok else 409)
    flash(message, "success" if ok else "error")
    if ok and request.form.get("buy_now"):
        return redirect(url_for("shop.cart_page"))
    return redirect(back_url("shop.cart_page"))


@shop_bp.post("/carrinho/atualizar")
def cart_update():
    product_id = request.form.get("product_id", "")
    quantity = parse_int(request.form.get("quantity"), default=0, minimum=0, maximum=99)
    product = _fetch_product(product_id)
    if product and not product["made_to_order"] and quantity > product["stock"]:
        quantity = product["stock"]
        flash(f'Só temos {product["stock"]} unidade(s) de "{product["name"]}".', "info")
    cart.set_quantity(product_id, quantity)
    return redirect(url_for("shop.cart_page"))


@shop_bp.post("/carrinho/remover")
def cart_remove():
    cart.remove(request.form.get("product_id", ""))
    flash("Item removido do carrinho.", "success")
    return redirect(url_for("shop.cart_page"))


# --------------------------------------------------------------------------- favoritos


@shop_bp.post("/favoritos/<product_id>")
def favorite_toggle(product_id):
    user = current_user()
    if not user:
        if _wants_json():
            return jsonify(ok=False, login=url_for("account.login", next=back_url())), 401
        flash("Entre na sua conta para salvar favoritos.", "info")
        return redirect(url_for("account.login", next=back_url()))

    client = user_client()
    try:
        existing = (
            client.table("favorites")
            .select("product_id")
            .eq("user_id", user["id"])
            .eq("product_id", product_id)
            .execute()
            .data
        )
        if existing:
            client.table("favorites").delete().eq("user_id", user["id"]).eq("product_id", product_id).execute()
            favorited, message = False, "Removido dos favoritos."
        else:
            client.table("favorites").insert({"product_id": product_id}).execute()
            favorited, message = True, "Salvo nos seus favoritos."
    except APIError as error:
        message = error_message(error, "Não foi possível atualizar seus favoritos.")
        if _wants_json():
            return jsonify(ok=False, message=message), 400
        flash(message, "error")
        return redirect(back_url())

    if _wants_json():
        return jsonify(ok=True, favorited=favorited, message=message)
    flash(message, "success")
    return redirect(back_url())


# --------------------------------------------------------------------------- avaliações


@shop_bp.post("/produtos/<slug>/avaliar")
@login_required
def review_create(slug):
    product = public_client().table("products").select("id").eq("slug", slug).maybe_single().execute()
    product = product.data if product else None
    if not product:
        abort(404)
    rating = parse_int(request.form.get("rating"), minimum=1, maximum=5)
    comment = request.form.get("comment", "").strip()
    target = url_for("public.product_page", slug=slug) + "#avaliacoes"
    if not rating:
        flash("Escolha uma nota de 1 a 5 estrelas.", "error")
        return redirect(target)
    if not 3 <= len(comment) <= 1000:
        flash("Escreva um comentário entre 3 e 1000 caracteres.", "error")
        return redirect(target)
    try:
        user_client().table("reviews").insert(
            {"product_id": product["id"], "rating": rating, "comment": comment}
        ).execute()
        flash("Obrigado pela avaliação!", "success")
    except APIError as error:
        if error.code == "23505":
            flash("Você já avaliou este produto.", "info")
        else:
            flash(error_message(error, "Não foi possível publicar sua avaliação."), "error")
    return redirect(target)


@shop_bp.post("/avaliacoes/<review_id>/excluir")
@login_required
def review_delete(review_id):
    try:
        user_client().table("reviews").delete().eq("id", review_id).eq("user_id", current_user()["id"]).execute()
        flash("Avaliação removida.", "success")
    except APIError as error:
        flash(error_message(error), "error")
    return redirect(back_url())


# --------------------------------------------------------------------------- checkout


def _checkout_form_defaults(user: dict) -> dict:
    return {
        "name": user.get("full_name", ""),
        "phone": user.get("phone", ""),
        "email": user.get("email", ""),
        "delivery_method": "pickup",
        "payment_method": "pix",
        "state": "PB",
        "city": "Picuí",
    }


def _checkout_payment_methods() -> dict:
    payment_methods = dict(PAYMENT_METHODS)
    if staging_checkout_enabled():
        payment_methods[MERCADOPAGO_TEST_PAYMENT] = MERCADOPAGO_TEST_PAYMENT_LABEL
    return payment_methods


def _validate_checkout(form: dict, payment_methods: dict | None = None) -> dict:
    allowed_payment_methods = payment_methods or PAYMENT_METHODS
    errors = {}
    if len(form.get("name", "").strip()) < 3:
        errors["name"] = "Informe seu nome completo."
    if len(digits(form.get("phone", ""))) < 10:
        errors["phone"] = "Informe um WhatsApp com DDD."
    if form.get("delivery_method") not in DELIVERY_METHODS:
        errors["delivery_method"] = "Escolha a forma de entrega."
    if form.get("payment_method") not in allowed_payment_methods:
        errors["payment_method"] = "Escolha a forma de pagamento."
    if form.get("delivery_method") == "delivery":
        for field, label in (
            ("street", "a rua"),
            ("number", "o número"),
            ("district", "o bairro"),
            ("city", "a cidade"),
        ):
            if not form.get(field, "").strip():
                errors[field] = f"Informe {label}."
        if form.get("state") not in BR_STATES:
            errors["state"] = "Escolha o estado."
        if form.get("zip") and len(digits(form["zip"])) != 8:
            errors["zip"] = "CEP deve ter 8 dígitos."
    return errors


def _mercadopago_preference_items(data: dict) -> list[dict] | None:
    if len(data["groups"]) != 1:
        return None
    artisan_ids = {line["product"].get("artisan_id") for line in data["lines"]}
    if len(artisan_ids) != 1 or None in artisan_ids:
        return None

    items = []
    for line in data["lines"]:
        product = line["product"]
        quantity = line["quantity"]
        try:
            price = Decimal(str(product["price"]))
            rounded_price = price.quantize(Decimal("0.01"))
        except (KeyError, ArithmeticError, ValueError):
            return None
        if (
            not isinstance(quantity, int)
            or isinstance(quantity, bool)
            or not 1 <= quantity <= 99
            or not price.is_finite()
            or price <= 0
            or (not product["made_to_order"] and quantity > product["stock"])
            or not product.get("id")
            or not str(product.get("name", "")).strip()
        ):
            return None
        items.append(
            {
                "id": str(product["id"]),
                "title": str(product["name"]).strip()[:255],
                "quantity": quantity,
                "currency_id": "BRL",
                "unit_price": float(rounded_price),
            }
        )
    return items or None


@shop_bp.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    user = current_user()
    data = build_cart()
    if not data["lines"]:
        for warning in data["warnings"]:
            flash(warning, "info")
        flash("Seu carrinho está vazio.", "info")
        return redirect(url_for("shop.cart_page"))
    own = [line for line in data["lines"] if line["product"]["artisan_id"] == user["id"]]
    if own:
        for line in own:
            cart.remove(line["product"]["id"])
        flash("Removemos do carrinho produtos da sua própria loja.", "info")
        return redirect(url_for("shop.cart_page"))

    form = _checkout_form_defaults(user)
    payment_methods = _checkout_payment_methods()
    errors: dict = {}
    if request.method == "POST":
        form = {
            key: request.form.get(key, "").strip()
            for key in (
                "name",
                "phone",
                "email",
                "delivery_method",
                "payment_method",
                "notes",
                "zip",
                "street",
                "number",
                "complement",
                "district",
                "city",
                "state",
            )
        }
        form["email"] = form["email"] or user["email"]
        errors = _validate_checkout(form, payment_methods)
        if data["warnings"]:
            for warning in data["warnings"]:
                flash(warning, "info")
            errors.setdefault("_cart", "Seu carrinho mudou. Revise antes de confirmar.")
        if not errors:
            if form["payment_method"] == MERCADOPAGO_TEST_PAYMENT:
                if len(data["groups"]) != 1:
                    errors["payment_method"] = (
                        "O Mercado Pago (teste) só está disponível para carrinhos de uma única artesã."
                    )
                else:
                    preference_items = _mercadopago_preference_items(data)
                    if not preference_items:
                        errors["_cart"] = "Não foi possível validar os produtos e quantidades do carrinho."
                        flash(errors["_cart"], "error")
                    else:
                        try:
                            checkout_url = create_test_checkout(preference_items)
                        except TestAccessTokenMissing:
                            flash("A credencial de teste do Mercado Pago não está configurada.", "error")
                        except TestReturnUrlUnavailable:
                            flash("Configure uma URL pública HTTPS para os retornos do checkout de teste.", "error")
                        except TestPreferenceUnavailable:
                            flash("Não foi possível iniciar o checkout de teste. Tente novamente.", "error")
                        else:
                            return redirect(checkout_url, code=303)
            else:
                items = [{"product_id": line["product"]["id"], "quantity": line["quantity"]} for line in data["lines"]]
                try:
                    order = user_client().rpc("place_order", {"p_items": items, "p_customer": form}).execute().data
                except APIError as error:
                    flash(error_message(error, "Não foi possível registrar o pedido. Tente novamente."), "error")
                else:
                    order = order[0] if isinstance(order, list) else order
                    cart.clear()
                    flash("Pedido realizado! As artesãs foram avisadas e vão confirmar com você.", "success")
                    return redirect(url_for("shop.order_detail", code=order["code"], novo=1))
        elif "_cart" not in errors:
            flash("Confira os campos destacados.", "error")

    return render_template(
        "shop/checkout.html",
        cart=data,
        form=form,
        errors=errors,
        states=BR_STATES,
        payment_methods=payment_methods,
        mercadopago_test_enabled=staging_checkout_enabled(),
    )


# --------------------------------------------------------------------------- pedidos


def _load_order(code: str) -> tuple[dict, list[dict]]:
    client = user_client()
    order = client.table("orders").select("*").eq("code", code.upper()).maybe_single().execute()
    order = order.data if order else None
    if not order:
        abort(404)
    items = (
        client.table("order_items")
        .select("*, artisan:profiles!order_items_artisan_id_fkey(store_name, full_name, slug, phone, city)")
        .eq("order_id", order["id"])
        .order("id")
        .execute()
        .data
        or []
    )
    return order, items


@shop_bp.get("/pedidos/<code>")
@login_required
def order_detail(code):
    order, items = _load_order(code)
    user = current_user()
    if order["buyer_id"] != user["id"]:
        return redirect(url_for("painel.orders", pedido=order["code"]))

    groups: dict[str, dict] = {}
    for item in items:
        artisan = item.get("artisan") or {}
        group = groups.setdefault(
            item.get("artisan_id") or "-", {"artisan": artisan, "items": [], "subtotal": Decimal(0)}
        )
        group["items"].append(item)
        group["subtotal"] += Decimal(str(item["line_total"]))
    progress = ["pending", "confirmed", "shipped", "delivered"]
    for group in groups.values():
        active = [i["status"] for i in group["items"] if i["status"] in progress]
        group["status"] = min(active, key=progress.index) if active else "cancelled"
        message = (
            f"Olá! Fiz o pedido {order['code']} no Feito no Seridó "
            f"({len(group['items'])} item(ns)). Podemos combinar o pagamento e a entrega?"
        )
        group["whatsapp"] = whatsapp_link(group["artisan"].get("phone", ""), message)

    can_cancel = order["status"] != "cancelled" and all(i["status"] in ("pending", "cancelled") for i in items)
    return render_template(
        "shop/order.html",
        order=order,
        groups=list(groups.values()),
        can_cancel=can_cancel,
        is_new=request.args.get("novo") == "1",
    )


@shop_bp.post("/pedidos/<code>/cancelar")
@login_required
def order_cancel(code):
    order, _ = _load_order(code)
    try:
        user_client().rpc("cancel_order", {"p_order_id": order["id"]}).execute()
        flash("Pedido cancelado.", "success")
    except APIError as error:
        flash(error_message(error), "error")
    return redirect(url_for("shop.order_detail", code=order["code"]))
