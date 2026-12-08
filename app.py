"""
Feito no Seridó — vitrine virtual de artesanato de Picuí e do Seridó paraibano.

Execução local:  python app.py   (ou: flask --app app run --debug)
Produção:        gunicorn app:app  (nunca "python app.py")
"""

import os
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
# .env é uma fonte local de Development; Staging/Production usam somente variáveis injetadas.
if (
    os.getenv("FEITO_SKIP_DOTENV") != "1"
    and os.getenv("APP_ENV", "").strip().lower() == "development"
):
    load_dotenv(BASE_DIR / ".env")

from flask import Flask, flash, redirect, render_template, request  # noqa: E402
from flask_wtf.csrf import CSRFError, CSRFProtect  # noqa: E402
from postgrest.exceptions import APIError  # noqa: E402
from werkzeug.middleware.proxy_fix import ProxyFix  # noqa: E402

from config import (  # noqa: E402
    Config,
    EnvironmentConfigurationError,
    require_app_environment,
    validate_supabase_project_identity,
    web_admin_credential_names,
)
from core import cart, helpers  # noqa: E402
from core.auth import current_user, refresh_if_needed  # noqa: E402
from core.icons import icon  # noqa: E402
from core.supabase import SupabaseNotConfigured  # noqa: E402
from routes import register_blueprints  # noqa: E402

csrf = CSRFProtect()


class InsecureConfigurationError(RuntimeError):
    """Configuração insegura para homologação/produção: o servidor não deve iniciar."""


def _check_deployed_config(app: Flask) -> None:
    """Em homologação/produção, recusa iniciar com configuração insegura."""
    environment = app.config.get("APP_ENV")
    if environment not in ("staging", "production"):
        return
    problems = []
    if app.config.get("SECRET_KEY_IS_EPHEMERAL"):
        problems.append("FLASK_SECRET_KEY não definida")
    if not app.config.get("SESSION_COOKIE_SECURE"):
        problems.append("SESSION_COOKIE_SECURE precisa ser true (HTTPS)")
    credential_values = dict(os.environ)
    credential_values.update(app.config)
    admin_credentials = web_admin_credential_names(credential_values)
    if admin_credentials:
        problems.append(
            "credenciais Supabase administrativas não podem estar no processo web "
            f"({', '.join(admin_credentials)})"
        )
    expected_ref_name = (
        "STAGING_PROJECT_REF" if environment == "staging" else "PRODUCTION_PROJECT_REF"
    )
    try:
        validate_supabase_project_identity(
            environment,
            app.config.get("SUPABASE_URL", ""),
            expected_project_ref=app.config.get(expected_ref_name),
        )
    except EnvironmentConfigurationError as error:
        problems.append(str(error))
    if problems:
        raise InsecureConfigurationError(
            f"Configuração insegura para APP_ENV={environment}: " + "; ".join(problems)
        )


def create_app(config_class: type = Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)
    app.config["APP_ENV"] = require_app_environment(app.config.get("APP_ENV"))
    csrf.init_app(app)
    _check_deployed_config(app)

    if app.config.get("TRUST_PROXY"):
        # Faz url_for(_external=True) gerar https:// atrás do proxy da hospedagem
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    if app.config.get("SECRET_KEY_IS_EPHEMERAL"):
        app.logger.warning(
            "FLASK_SECRET_KEY não definida na configuração: as sessões serão perdidas a cada reinício."
        )

    register_blueprints(app)
    _register_template_helpers(app)
    _register_error_handlers(app)

    @app.before_request
    def _refresh_session():
        if request.endpoint and request.endpoint != "static":
            refresh_if_needed()

    @app.after_request
    def _security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    return app


def _register_template_helpers(app: Flask) -> None:
    app.jinja_env.filters.update(
        brl=helpers.brl,
        date=helpers.format_date,
        datetime=lambda value: helpers.format_date(value, with_time=True),
        initials=helpers.initials,
    )
    # Globais ficam disponíveis também dentro de macros importados
    app.jinja_env.globals.update(
        icon=icon,
        status_label=helpers.status_label,
        status_tone=helpers.status_tone,
        ORDER_STATUS=helpers.ORDER_STATUS,
        PRODUCT_STATUS=helpers.PRODUCT_STATUS,
        PAYMENT_METHODS=helpers.PAYMENT_METHODS,
        DELIVERY_METHODS=helpers.DELIVERY_METHODS,
        whatsapp_link=helpers.whatsapp_link,
        current_year=datetime.now().year,
    )

    @app.context_processor
    def inject_globals():
        return {
            "current_user": current_user(),
            "cart_count": cart.count(),
            "site_name": app.config["SITE_NAME"],
            "site_tagline": app.config["SITE_TAGLINE"],
            "contact_email": app.config.get("CONTACT_EMAIL"),
            "contact_whatsapp": helpers.whatsapp_link(app.config.get("CONTACT_WHATSAPP", "")),
        }


def _register_error_handlers(app: Flask) -> None:
    @app.errorhandler(404)
    def not_found(_error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def too_large(_error):
        flash("Os arquivos enviados são grandes demais. Envie imagens de até 5 MB cada.", "error")
        return redirect(helpers.back_url())

    @app.errorhandler(CSRFError)
    def csrf_error(_error):
        flash("O formulário expirou. Recarregue a página e tente novamente.", "error")
        return redirect(helpers.back_url())

    @app.errorhandler(SupabaseNotConfigured)
    def not_configured(error):
        return render_template("errors/setup.html", reason="env", detail=str(error)), 503

    @app.errorhandler(APIError)
    def api_error(error):
        if helpers.is_missing_schema(error):
            return render_template("errors/setup.html", reason="schema", detail=error.message), 503
        app.logger.exception("Erro do Supabase")
        return render_template("errors/500.html"), 500

    @app.errorhandler(500)
    def server_error(_error):
        return render_template("errors/500.html"), 500


app = create_app()

if __name__ == "__main__":
    # O depurador do Werkzeug permite executar código: só no ambiente de desenvolvimento.
    app.run(debug=app.config["APP_ENV"] == "development")
