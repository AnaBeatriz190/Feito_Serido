"""Conta: login, cadastro, recuperação de senha, perfil, pedidos e favoritos."""

from __future__ import annotations

import re

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from postgrest.exceptions import APIError

from core import catalog
from core.auth import current_user, load_profile, login_required, login_user, logout_user
from core.helpers import digits, error_message, is_missing_schema, safe_next
from core.supabase import FlaskSessionStorage, auth_client, user_client

account_bp = Blueprint("account", __name__, url_prefix="/conta")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8


def _callback_url() -> str:
    return url_for("account.callback", _external=True)


@account_bp.route("/entrar", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(safe_next())
    email = request.form.get("email", "").strip().lower()
    if request.method == "POST":
        password = request.form.get("password", "")
        if not EMAIL_RE.match(email) or not password:
            flash("Informe e-mail e senha.", "error")
        else:
            try:
                response = auth_client().auth.sign_in_with_password({"email": email, "password": password})
                login_user(response.session)
            except Exception as error:
                logout_user()
                if is_missing_schema(error):
                    raise
                flash(error_message(error), "error")
            else:
                user = current_user()
                flash(f"Olá, {user['first_name']}! Que bom ter você de volta.", "success")
                default = "painel.dashboard" if user["is_artisan"] else "public.home"
                return redirect(safe_next(default))
    return render_template("account/login.html", email=email, next=request.values.get("next", ""))


def _validate_register(form: dict) -> dict:
    errors = {}
    if len(form["full_name"]) < 3:
        errors["full_name"] = "Informe seu nome completo."
    if not EMAIL_RE.match(form["email"]):
        errors["email"] = "Informe um e-mail válido."
    if len(digits(form["phone"])) < 10:
        errors["phone"] = "Informe um WhatsApp com DDD."
    if len(form["password"]) < MIN_PASSWORD:
        errors["password"] = f"A senha precisa ter pelo menos {MIN_PASSWORD} caracteres."
    elif form["password"] != form["password_confirm"]:
        # Falso positivo do Bandit (B105): é a mensagem de erro do campo, não uma senha.
        errors["password_confirm"] = "As senhas não coincidem."  # noqa: S105  # nosec B105
    if form["role"] == "artisan":
        if len(form["store_name"]) < 2:
            errors["store_name"] = "Informe o nome da sua loja ou ateliê."
        if not form["city"]:
            errors["city"] = "Informe sua cidade."
    if not form["terms"]:
        errors["terms"] = "É preciso aceitar os termos para criar a conta."
    return errors


@account_bp.route("/cadastrar", methods=["GET", "POST"])
def register():
    if current_user():
        return redirect(url_for("public.home"))
    role = request.values.get("perfil", "buyer")
    form = {"role": "artisan" if role in ("artisan", "artesa") else "buyer", "city": "Picuí"}
    errors: dict = {}
    if request.method == "POST":
        form = {
            "full_name": request.form.get("full_name", "").strip(),
            "email": request.form.get("email", "").strip().lower(),
            "phone": request.form.get("phone", "").strip(),
            "password": request.form.get("password", ""),
            "password_confirm": request.form.get("password_confirm", ""),
            "role": "artisan" if request.form.get("role") == "artisan" else "buyer",
            "store_name": request.form.get("store_name", "").strip(),
            "city": request.form.get("city", "").strip(),
            "craft": request.form.get("craft", "").strip(),
            "terms": request.form.get("terms") == "on",
        }
        errors = _validate_register(form)
        if not errors:
            metadata = {"full_name": form["full_name"], "phone": form["phone"], "role": form["role"]}
            if form["role"] == "artisan":
                metadata.update(store_name=form["store_name"], city=form["city"], craft=form["craft"])
            try:
                response = auth_client().auth.sign_up(
                    {
                        "email": form["email"],
                        "password": form["password"],
                        "options": {"data": metadata, "email_redirect_to": _callback_url()},
                    }
                )
            except Exception as error:
                flash(error_message(error), "error")
            else:
                if response.session:
                    login_user(response.session)
                    flash("Conta criada! Boas-vindas ao Feito no Seridó.", "success")
                    return redirect(url_for("painel.dashboard" if form["role"] == "artisan" else "public.home"))
                return render_template("account/check_email.html", email=form["email"])
        else:
            flash("Confira os campos destacados.", "error")
    form.pop("password", None)
    form.pop("password_confirm", None)
    return render_template("account/register.html", form=form, errors=errors)


@account_bp.post("/sair")
def logout():
    logout_user()
    flash("Você saiu da sua conta.", "success")
    return redirect(url_for("public.home"))


@account_bp.route("/recuperar-senha", methods=["GET", "POST"])
def forgot_password():
    email = request.form.get("email", "").strip().lower()
    if request.method == "POST":
        if not EMAIL_RE.match(email):
            flash("Informe um e-mail válido.", "error")
        else:
            try:
                auth_client().auth.reset_password_for_email(email, {"redirect_to": _callback_url()})
            except Exception as error:
                message = error_message(error)
                if "Muitas tentativas" in message:
                    flash(message, "error")
                    return render_template("account/forgot.html", email=email)
            # Mesma resposta exista ou não a conta (evita descobrir e-mails cadastrados)
            flash("Se houver uma conta com este e-mail, enviamos um link para redefinir a senha.", "success")
            return redirect(url_for("account.login"))
    return render_template("account/forgot.html", email=email)


@account_bp.get("/callback")
def callback():
    """Destino dos links de confirmação de e-mail e de recuperação de senha."""
    code = request.args.get("code")
    if request.args.get("error_description"):
        flash("O link expirou ou já foi usado. Solicite um novo.", "error")
        return redirect(url_for("account.login"))
    if not code:
        return redirect(url_for("account.login"))

    pending = session.get(FlaskSessionStorage.KEY) or {}
    is_recovery = any(str(value).endswith("/PASSWORD_RECOVERY") for value in pending.values())
    try:
        response = auth_client().auth.exchange_code_for_session({"auth_code": code})
    except Exception:
        # Link aberto em outro navegador: o e-mail já foi confirmado pelo Supabase
        flash("E-mail confirmado! Entre com seu e-mail e senha.", "success")
        return redirect(url_for("account.login"))

    login_user(response.session)
    if is_recovery:
        session["password_recovery"] = True
        return redirect(url_for("account.new_password"))
    flash("E-mail confirmado! Sua conta está ativa.", "success")
    user = current_user()
    return redirect(url_for("painel.dashboard" if user and user["is_artisan"] else "public.home"))


@account_bp.route("/nova-senha", methods=["GET", "POST"])
@login_required
def new_password():
    if request.method == "POST":
        password = request.form.get("password", "")
        if len(password) < MIN_PASSWORD:
            flash(f"A senha precisa ter pelo menos {MIN_PASSWORD} caracteres.", "error")
        elif password != request.form.get("password_confirm", ""):
            flash("As senhas não coincidem.", "error")
        else:
            auth = session["auth"]
            try:
                client = auth_client()
                client.auth.set_session(auth["access_token"], auth["refresh_token"])
                client.auth.update_user({"password": password})
            except Exception as error:
                flash(error_message(error), "error")
            else:
                session.pop("password_recovery", None)
                flash("Senha atualizada com sucesso.", "success")
                return redirect(url_for("account.profile"))
    return render_template("account/new_password.html", recovery=session.get("password_recovery"))


@account_bp.route("/perfil", methods=["GET", "POST"])
@login_required
def profile():
    user = current_user()
    errors: dict = {}
    if request.method == "POST":
        action = request.form.get("action")
        client = user_client()
        try:
            if action == "become_artisan":
                store_name = request.form.get("store_name", "").strip()
                if len(store_name) < 2:
                    errors["store_name"] = "Informe o nome da sua loja."
                    raise ValueError
                client.rpc(
                    "become_artisan",
                    {
                        "p_store_name": store_name,
                        "p_city": request.form.get("city", "").strip(),
                        "p_craft": request.form.get("craft", "").strip(),
                    },
                ).execute()
                load_profile()
                flash("Sua loja está ativa! Cadastre seu primeiro produto.", "success")
                return redirect(url_for("painel.product_new"))
            full_name = request.form.get("full_name", "").strip()
            phone = request.form.get("phone", "").strip()
            if len(full_name) < 3:
                errors["full_name"] = "Informe seu nome completo."
            if phone and len(digits(phone)) < 10:
                errors["phone"] = "Informe um WhatsApp com DDD."
            if errors:
                raise ValueError
            client.table("profiles").update({"full_name": full_name, "phone": phone}).eq("id", user["id"]).execute()
            load_profile()
            flash("Dados atualizados.", "success")
            return redirect(url_for("account.profile"))
        except ValueError:
            flash("Confira os campos destacados.", "error")
        except APIError as error:
            flash(error_message(error), "error")
    return render_template("account/profile.html", user=current_user(), errors=errors)


@account_bp.get("/pedidos")
@login_required
def orders():
    user = current_user()
    rows = (
        user_client()
        .table("orders")
        .select(
            "id, code, status, total, created_at, delivery_method, order_items(product_name, product_image, quantity)"
        )
        .eq("buyer_id", user["id"])
        .order("created_at", desc=True)
        .limit(100)
        .execute()
        .data
        or []
    )
    return render_template("account/orders.html", orders=rows)


@account_bp.get("/favoritos")
@login_required
def favorites():
    user = current_user()
    rows = (
        user_client()
        .table("favorites")
        .select("created_at, product:products(" + catalog.PRODUCT_CARD_FIELDS + ", status)")
        .eq("user_id", user["id"])
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )
    products = [row["product"] for row in rows if row.get("product") and row["product"].get("status") == "published"]
    return render_template(
        "account/favorites.html",
        products=products,
        favorites={p["id"] for p in products},
    )
