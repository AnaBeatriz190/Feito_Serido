"""Demonstração isolada do Checkout Pro com credenciais e preferência de teste."""

from __future__ import annotations

import ipaddress
import json
import os
import re
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from flask import Blueprint, abort, current_app, redirect, render_template, request, url_for

mercadopago_demo_bp = Blueprint("mercadopago_demo", __name__, url_prefix="/demonstracao/mercado-pago")

PREFERENCES_API_URL = "https://api.mercadopago.com/checkout/preferences"
SANDBOX_CHECKOUT_HOST = "sandbox.mercadopago.com.br"
MERCADOPAGO_TEST_PAYMENT = "mercadopago_test"
MERCADOPAGO_TEST_PAYMENT_LABEL = "Mercado Pago (teste)"


class TestAccessTokenMissing(RuntimeError):
    """A credencial de teste não foi configurada no ambiente do servidor."""


class TestPreferenceUnavailable(RuntimeError):
    """A preferência ou seu endereço de sandbox não pôde ser validado."""


class TestReturnUrlUnavailable(RuntimeError):
    """A URL pública HTTPS de retorno de teste não está configurada corretamente."""


def staging_checkout_enabled() -> bool:
    """A opção no checkout normal só pode ser habilitada explicitamente em Staging."""
    return (
        current_app.config.get("APP_ENV") == "staging"
        and current_app.config.get("MERCADOPAGO_TEST_DEMO_ENABLED") is True
    )


def _demo_enabled() -> bool:
    environment = current_app.config.get("APP_ENV")
    if environment not in {"development", "staging"} or not current_app.config.get("MERCADOPAGO_TEST_DEMO_ENABLED"):
        return False
    if environment == "development":
        original_environment = request.environ.get("werkzeug.proxy_fix.orig", {})
        remote_addr = original_environment.get("REMOTE_ADDR", request.remote_addr) or ""
        try:
            return ipaddress.ip_address(remote_addr).is_loopback
        except ValueError:
            return False
    return True


def _sandbox_checkout_url(preference: dict) -> str | None:
    value = preference.get("sandbox_init_point")
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
        query = parse_qs(parsed.query)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.hostname != SANDBOX_CHECKOUT_HOST
        or parsed.username
        or parsed.password
        or port not in (None, 443)
        or parsed.path != "/checkout/v1/redirect"
        or not query.get("pref_id", [""])[0]
    ):
        return None
    return value


def _test_return_base_url() -> str:
    value = os.getenv("MERCADOPAGO_TEST_RETURN_BASE_URL", "").strip()
    if not value:
        raise TestReturnUrlUnavailable
    try:
        parsed = urlsplit(value)
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        raise TestReturnUrlUnavailable from None
    if (
        parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or port not in (None, 443)
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
        or not re.fullmatch(r"(?=.{1,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", hostname)
        or hostname.endswith((".localhost", ".local", ".test", ".invalid", ".example"))
    ):
        raise TestReturnUrlUnavailable
    return f"https://{hostname}"


def _test_back_urls() -> dict[str, str]:
    base_url = _test_return_base_url()
    return {
        outcome: f"{base_url}{url_for('mercadopago_demo.payment_return', outcome=outcome)}"
        for outcome in ("success", "pending", "failure")
    }


def _create_preference(items: list[dict], access_token: str) -> dict | None:
    payload = json.dumps({"items": items, "back_urls": _test_back_urls(), "auto_return": "approved"}).encode("utf-8")
    api_request = Request(
        PREFERENCES_API_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        # This is a fixed HTTPS endpoint, not a URL supplied by the request.
        with urlopen(api_request, timeout=10) as response:  # noqa: S310  # nosec B310
            if response.status not in (200, 201):
                return None
            result = json.loads(response.read())
    except (
        HTTPError,
        HTTPException,
        URLError,
        TimeoutError,
        OSError,
        UnicodeDecodeError,
        json.JSONDecodeError,
    ):
        return None
    return result if isinstance(result, dict) else None


def create_test_checkout(items: list[dict]) -> str:
    """Cria uma preferência de teste e retorna somente um destino sandbox validado."""
    access_token = os.getenv("MERCADOPAGO_TEST_ACCESS_TOKEN", "").strip()
    if not access_token:
        raise TestAccessTokenMissing
    preference = _create_preference(items, access_token)
    checkout_url = _sandbox_checkout_url(preference) if preference else None
    if not checkout_url:
        raise TestPreferenceUnavailable
    return checkout_url


@mercadopago_demo_bp.get("/")
def checkout_demo():
    if not _demo_enabled():
        abort(404)
    return render_template("mercadopago_demo.html")


@mercadopago_demo_bp.get("/retorno/<outcome>")
def payment_return(outcome: str):
    if not _demo_enabled() or outcome not in {"success", "pending", "failure"}:
        abort(404)
    if request.query_string:
        return redirect(url_for("mercadopago_demo.payment_return", outcome=outcome), code=303)
    return render_template("mercadopago_demo_return.html", outcome=outcome)
