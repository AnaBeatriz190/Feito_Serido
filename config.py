"""Configuração da aplicação e seleção explícita das fontes por ambiente."""

import base64
import json
import os
import re
import secrets
from collections.abc import Mapping
from pathlib import Path
from typing import TypedDict
from urllib.parse import urlsplit

from dotenv import dotenv_values

BASE_DIR = Path(__file__).resolve().parent
ENVIRONMENTS = ("development", "test", "staging", "production")


class AppEnvironmentError(RuntimeError):
    """O ambiente da aplicação precisa ser selecionado explicitamente."""


class EnvironmentConfigurationError(AppEnvironmentError):
    """A configuração administrativa não corresponde ao ambiente selecionado."""


class EnvironmentConfig(TypedDict):
    APP_ENV: str
    SUPABASE_PROJECT_REF: str
    SECRET_KEY: str
    SECRET_KEY_IS_EPHEMERAL: bool
    SUPABASE_URL: str
    SUPABASE_PUBLISHABLE_KEY: str
    SUPABASE_SECRET_KEY: str
    CONTACT_EMAIL: str
    CONTACT_WHATSAPP: str
    SESSION_COOKIE_SECURE: bool


class StagingConnectionConfig(TypedDict):
    APP_ENV: str
    SUPABASE_URL: str
    SUPABASE_PROJECT_REF: str


_PROJECT_REF_PATTERN = re.compile(r"[a-z0-9]{20}\Z")
_WEB_ADMIN_CREDENTIAL_NAMES = (
    "SUPABASE_SECRET_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_ACCESS_TOKEN",
    "SUPABASE_DB_PASSWORD",
    "SUPABASE_DB_URL",
    "SUPABASE_JWT_SECRET",
    "DATABASE_URL",
    "PGPASSWORD",
)
_PUBLISHABLE_KEY_NAMES = (
    "SUPABASE_PUBLISHABLE_KEY",
    "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY",
    "SUPABASE_ANON_KEY",
)


def validate_supabase_project_identity(
    environment: str,
    supabase_url: str,
    *,
    expected_project_ref: str | None,
) -> str | None:
    """Validate the configured project without making a network request."""
    selected_environment = require_app_environment(environment)
    if selected_environment in {"development", "test"}:
        return None

    reference_name = (
        "STAGING_PROJECT_REF" if selected_environment == "staging" else "PRODUCTION_PROJECT_REF"
    )
    expected_ref = (expected_project_ref or "").strip()
    if not expected_ref:
        raise EnvironmentConfigurationError(
            f"{reference_name} deve ser definido explicitamente para {selected_environment}."
        )
    if not _PROJECT_REF_PATTERN.fullmatch(expected_ref):
        raise EnvironmentConfigurationError(
            f"{reference_name} deve conter uma referência válida de projeto Supabase."
        )

    try:
        parsed = urlsplit(supabase_url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        raise EnvironmentConfigurationError(
            f"SUPABASE_URL inválida para {reference_name}; configuração recusada."
        ) from None

    if (
        parsed.scheme != "https"
        or not hostname
        or parsed.username
        or parsed.password
        or port not in (None, 443)
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
        or hostname.lower() != f"{expected_ref}.supabase.co"
    ):
        raise EnvironmentConfigurationError(
            f"SUPABASE_URL não corresponde a {reference_name}; configuração recusada."
        )
    return expected_ref


def web_admin_credential_names(values: Mapping[str, str | None]) -> tuple[str, ...]:
    """Return names of privileged Supabase credentials present in web configuration."""
    present = [
        name
        for name in _WEB_ADMIN_CREDENTIAL_NAMES
        if (values.get(name) or "").strip()
    ]
    for name in _PUBLISHABLE_KEY_NAMES:
        value = (values.get(name) or "").strip()
        parts = value.split(".")
        role = None
        if len(parts) == 3:
            try:
                payload = parts[1] + "=" * (-len(parts[1]) % 4)
                decoded = json.loads(base64.urlsafe_b64decode(payload))
                role = decoded.get("role") if isinstance(decoded, dict) else None
            except (ValueError, json.JSONDecodeError):
                role = None
        if value.startswith("sb_secret_") or role == "service_role":
            present.append(name)
    return tuple(dict.fromkeys(present))


def require_app_environment(value: str | None) -> str:
    if value is None or not value.strip():
        raise AppEnvironmentError(
            "APP_ENV deve ser definido explicitamente como development, test, staging ou production."
        )

    environment = value.strip().lower()
    if environment not in ENVIRONMENTS:
        raise AppEnvironmentError(
            "APP_ENV inválido. Use development, test, staging ou production."
        )
    return environment


_CONFIG_SOURCE_NAMES = (
    "SUPABASE_URL",
    "NEXT_PUBLIC_SUPABASE_URL",
    "SUPABASE_PUBLISHABLE_KEY",
    "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY",
    "SUPABASE_ANON_KEY",
    "SUPABASE_SECRET_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_ACCESS_TOKEN",
    "SUPABASE_DB_PASSWORD",
    "SUPABASE_DB_URL",
    "SUPABASE_JWT_SECRET",
    "DATABASE_URL",
    "PGPASSWORD",
    "STAGING_PROJECT_REF",
    "PRODUCTION_PROJECT_REF",
    "FLASK_SECRET_KEY",
    "SECRET_KEY",
    "SESSION_COOKIE_SECURE",
    "CONTACT_EMAIL",
    "CONTACT_WHATSAPP",
)


def _load_selected_environment_values(
    *,
    process_environment: Mapping[str, str],
    project_dir: Path | None,
    allowed_environments: tuple[str, ...],
) -> tuple[str, Mapping[str, str | None]]:
    try:
        selected_environment = require_app_environment(process_environment.get("APP_ENV"))
    except AppEnvironmentError as error:
        raise EnvironmentConfigurationError(str(error)) from error

    if selected_environment not in allowed_environments:
        raise EnvironmentConfigurationError(
            f"Esta operação exige APP_ENV em: {', '.join(allowed_environments)}."
        )

    if any(name in process_environment for name in _CONFIG_SOURCE_NAMES):
        values = process_environment
    else:
        env_file = (project_dir or BASE_DIR) / f".env.{selected_environment}"
        if not env_file.is_file():
            raise EnvironmentConfigurationError(
                f"Defina as variáveis do ambiente ou crie o arquivo selecionado "
                f".env.{selected_environment}."
            )

        values = dotenv_values(env_file, encoding="utf-8", interpolate=False)
        file_environment = values.get("APP_ENV")
        try:
            configured_file_environment = require_app_environment(file_environment)
        except AppEnvironmentError as error:
            raise EnvironmentConfigurationError(
                f"APP_ENV precisa estar definido no arquivo .env.{selected_environment}."
            ) from error
        if configured_file_environment != selected_environment:
            raise EnvironmentConfigurationError(
                f"APP_ENV no arquivo selecionado não corresponde ao ambiente "
                f"'{selected_environment}'."
            )

    return selected_environment, values


def _environment_value(values: Mapping[str, str | None], *names: str) -> str:
    for name in names:
        value = values.get(name)
        if value and value.strip():
            return value.strip()
    return ""


def load_staging_connection_config(
    *,
    environ: Mapping[str, str] | None = None,
    project_dir: Path | None = None,
) -> StagingConnectionConfig:
    """Load only the selected Staging URL; never mix process and file values."""
    process_environment = os.environ if environ is None else environ
    selected_environment, values = _load_selected_environment_values(
        process_environment=process_environment,
        project_dir=project_dir,
        allowed_environments=("staging",),
    )
    url = _environment_value(values, "SUPABASE_URL", "NEXT_PUBLIC_SUPABASE_URL").rstrip("/")
    if not url:
        raise EnvironmentConfigurationError(
            "SUPABASE_URL está ausente na fonte selecionada para Staging."
        )
    project_ref = validate_supabase_project_identity(
        selected_environment,
        url,
        expected_project_ref=_environment_value(values, "STAGING_PROJECT_REF"),
    )
    return StagingConnectionConfig(
        APP_ENV=selected_environment,
        SUPABASE_URL=url,
        SUPABASE_PROJECT_REF=project_ref or "",
    )


def load_admin_environment_config(
    *,
    environ: Mapping[str, str] | None = None,
    project_dir: Path | None = None,
) -> EnvironmentConfig:
    """Load one explicit Staging/Production source without combining credentials."""
    process_environment = os.environ if environ is None else environ
    selected_environment, values = _load_selected_environment_values(
        process_environment=process_environment,
        project_dir=project_dir,
        allowed_environments=("staging", "production"),
    )
    url = _environment_value(values, "SUPABASE_URL", "NEXT_PUBLIC_SUPABASE_URL").rstrip("/")
    publishable_key = _environment_value(
        values,
        "SUPABASE_PUBLISHABLE_KEY",
        "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY",
        "SUPABASE_ANON_KEY",
    )
    secret_key = _environment_value(values, "SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_ROLE_KEY")
    missing = [
        name
        for name, value in (
            ("SUPABASE_URL", url),
            ("SUPABASE_PUBLISHABLE_KEY", publishable_key),
            ("SUPABASE_SECRET_KEY", secret_key),
        )
        if not value
    ]
    if missing:
        raise EnvironmentConfigurationError(
            f"Configuração administrativa incompleta ({', '.join(missing)}); "
            "nenhum valor será carregado de outra fonte."
        )
    project_ref = validate_supabase_project_identity(
        selected_environment,
        url,
        expected_project_ref=_environment_value(
            values,
            "STAGING_PROJECT_REF"
            if selected_environment == "staging"
            else "PRODUCTION_PROJECT_REF",
        ),
    )

    flask_secret = _environment_value(values, "FLASK_SECRET_KEY", "SECRET_KEY")
    secure_cookie = _environment_value(values, "SESSION_COOKIE_SECURE").lower() in {
        "1",
        "true",
        "yes",
        "on",
        "sim",
    }
    return EnvironmentConfig(
        APP_ENV=selected_environment,
        SUPABASE_PROJECT_REF=project_ref or "",
        SECRET_KEY=flask_secret or secrets.token_hex(32),
        SECRET_KEY_IS_EPHEMERAL=not flask_secret,
        SUPABASE_URL=url,
        SUPABASE_PUBLISHABLE_KEY=publishable_key,
        SUPABASE_SECRET_KEY=secret_key,
        CONTACT_EMAIL=_environment_value(values, "CONTACT_EMAIL"),
        CONTACT_WHATSAPP=_environment_value(values, "CONTACT_WHATSAPP"),
        SESSION_COOKIE_SECURE=secure_cookie,
    )


def require_production_write_authorization(
    environment: str,
    *,
    authorized: bool,
) -> None:
    selected_environment = require_app_environment(environment)
    if selected_environment not in {"staging", "production"}:
        raise PermissionError(
            "Escritas administrativas são permitidas somente em Staging ou Production."
        )
    if selected_environment == "production" and not authorized:
        raise PermissionError(
            "Escritas administrativas em Production exigem a opção "
            "--allow-production-writes."
        )


def _env(*names: str, default: str = "") -> str:
    """Retorna o primeiro valor não vazio entre as variáveis informadas."""
    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return default


def _flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "sim"}


def _app_version() -> str:
    """Versão publicada: APP_VERSION (definida no deploy) ou o arquivo VERSION do pacote."""
    version = _env("APP_VERSION")
    if version:
        return version
    version_file = BASE_DIR / "VERSION"
    if version_file.is_file():
        return version_file.read_text(encoding="utf-8").strip() or "dev"
    return "dev"


class Config:
    # development | test | staging | production
    APP_ENV = os.getenv("APP_ENV", "").strip().lower()
    APP_VERSION = _app_version()
    # Atrás de um proxy reverso com HTTPS (a maioria das hospedagens), ative TRUST_PROXY=1
    TRUST_PROXY = _flag("TRUST_PROXY", default=False)
    MERCADOPAGO_TEST_DEMO_ENABLED = _flag("MERCADOPAGO_TEST_DEMO_ENABLED", default=False)

    SECRET_KEY = _env("FLASK_SECRET_KEY", "SECRET_KEY")
    SECRET_KEY_IS_EPHEMERAL = not SECRET_KEY
    if not SECRET_KEY:
        # Sem chave fixa, as sessões expiram a cada reinício do servidor.
        SECRET_KEY = secrets.token_hex(32)

    # Aceita tanto os nomes "SUPABASE_*" quanto os "NEXT_PUBLIC_SUPABASE_*"
    SUPABASE_URL = _env("SUPABASE_URL", "NEXT_PUBLIC_SUPABASE_URL").rstrip("/")
    STAGING_PROJECT_REF = _env("STAGING_PROJECT_REF")
    PRODUCTION_PROJECT_REF = _env("PRODUCTION_PROJECT_REF")
    SUPABASE_PUBLISHABLE_KEY = _env(
        "SUPABASE_PUBLISHABLE_KEY", "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "SUPABASE_ANON_KEY"
    )
    # Usada apenas por scripts administrativos (ex.: scripts/seed_demo.py), nunca no navegador.
    # Não deve ser definida no servidor web de homologação/produção (scripts/ci/check_config.py).
    SUPABASE_SECRET_KEY = _env("SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_ROLE_KEY")

    STORAGE_BUCKET = "product-images"
    MAX_IMAGES_PER_PRODUCT = 6
    MAX_IMAGE_BYTES = 5 * 1024 * 1024
    MAX_CONTENT_LENGTH = 32 * 1024 * 1024  # limite total do upload (várias imagens)

    PRODUCTS_PER_PAGE = 12

    SITE_NAME = "Feito no Seridó"
    SITE_TAGLINE = "Artesanato de Picuí e do Seridó, direto de quem faz"
    CONTACT_EMAIL = _env("CONTACT_EMAIL")
    CONTACT_WHATSAPP = _env("CONTACT_WHATSAPP")

    SESSION_COOKIE_NAME = "feito_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _flag("SESSION_COOKIE_SECURE", default=False)
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 24 * 14  # 14 dias

    WTF_CSRF_TIME_LIMIT = None  # o token vale enquanto durar a sessão
