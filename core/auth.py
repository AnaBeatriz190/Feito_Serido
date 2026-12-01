"""Sessão de login: guarda os tokens do Supabase no cookie assinado do Flask."""

from __future__ import annotations

import time
from functools import wraps

from flask import flash, g, redirect, request, session, url_for

from .supabase import auth_client, user_client

REFRESH_MARGIN_SECONDS = 120


def _store_tokens(sb_session) -> None:
    session["auth"] = {
        "access_token": sb_session.access_token,
        "refresh_token": sb_session.refresh_token,
        "expires_at": int(sb_session.expires_at or time.time() + int(sb_session.expires_in or 3600)),
        "user_id": sb_session.user.id,
        "email": sb_session.user.email or "",
    }
    g.pop("supabase_user", None)


def load_profile() -> dict:
    """Lê o perfil da pessoa logada e guarda na sessão os campos usados no layout."""
    auth = session.get("auth") or {}
    if not auth:
        return {}
    result = (
        user_client()
        .table("profiles")
        .select("id, role, full_name, phone, store_name, slug, city, craft, avatar_url")
        .eq("id", auth["user_id"])
        .maybe_single()
        .execute()
    )
    profile = (result.data if result else None) or {}
    session["profile"] = {
        "role": profile.get("role", "buyer"),
        "full_name": profile.get("full_name", ""),
        "phone": profile.get("phone", ""),
        "store_name": profile.get("store_name"),
        "slug": profile.get("slug"),
    }
    return profile


def login_user(sb_session) -> None:
    session.permanent = True
    _store_tokens(sb_session)
    load_profile()


def logout_user() -> None:
    for key in ("auth", "profile"):
        session.pop(key, None)
    g.pop("supabase_user", None)


def refresh_if_needed() -> None:
    """Renova o token de acesso antes de expirar. Chamado em toda requisição."""
    auth = session.get("auth")
    if not auth:
        return
    if auth.get("expires_at", 0) - REFRESH_MARGIN_SECONDS > time.time():
        return
    try:
        response = auth_client().auth.refresh_session(auth["refresh_token"])
    except Exception:
        response = None
    if response and response.session:
        _store_tokens(response.session)
    else:
        logout_user()
        flash("Sua sessão expirou. Entre novamente.", "info")


def current_user() -> dict | None:
    auth = session.get("auth")
    if not auth:
        return None
    profile = session.get("profile") or {}
    first_name = (profile.get("full_name") or auth.get("email", "")).split(" ")[0].split("@")[0]
    return {
        "id": auth["user_id"],
        "email": auth.get("email", ""),
        "role": profile.get("role", "buyer"),
        "full_name": profile.get("full_name", ""),
        "first_name": first_name,
        "phone": profile.get("phone", ""),
        "store_name": profile.get("store_name"),
        "slug": profile.get("slug"),
        "is_artisan": profile.get("role") in {"artisan", "admin"},
    }


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("auth"):
            flash("Entre na sua conta para continuar.", "info")
            return redirect(url_for("account.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)

    return wrapper


def artisan_required(view):
    @wraps(view)
    @login_required
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user or not user["is_artisan"]:
            flash("Esta área é para artesãs e artesãos. Ative sua loja para começar a vender.", "info")
            return redirect(url_for("account.profile"))
        return view(*args, **kwargs)

    return wrapper
