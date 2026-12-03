"""
Health checks para deploy e monitoramento.

- /healthz        o processo está no ar (não acessa o banco; responde rápido)
- /healthz/ready  o servidor consegue consultar o Supabase (leitura pública de categorias)

As respostas nunca incluem detalhes de erro, credenciais ou dados internos.
"""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify

from core.supabase import public_client

health_bp = Blueprint("health", __name__)


def _payload(status: str, **extra):
    response = jsonify(
        status=status,
        version=current_app.config.get("APP_VERSION", "dev"),
        environment=current_app.config.get("APP_ENV", "development"),
        **extra,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@health_bp.get("/healthz")
def liveness():
    return _payload("ok")


@health_bp.get("/healthz/ready")
def readiness():
    try:
        public_client().table("categories").select("id").limit(1).execute()
    except Exception:
        current_app.logger.exception("Health check: Supabase indisponível")
        return _payload("unavailable", checks={"supabase": "error"}), 503
    return _payload("ok", checks={"supabase": "ok"})
