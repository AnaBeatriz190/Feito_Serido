"""Configuração da aplicação, lida das variáveis de ambiente (.env)."""

import os
import secrets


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


class Config:
    SECRET_KEY = _env("FLASK_SECRET_KEY", "SECRET_KEY")
    SECRET_KEY_IS_EPHEMERAL = not SECRET_KEY
    if not SECRET_KEY:
        # Sem chave fixa, as sessões expiram a cada reinício do servidor.
        SECRET_KEY = secrets.token_hex(32)

    # Aceita tanto os nomes "SUPABASE_*" quanto os "NEXT_PUBLIC_SUPABASE_*"
    SUPABASE_URL = _env("SUPABASE_URL", "NEXT_PUBLIC_SUPABASE_URL").rstrip("/")
    SUPABASE_PUBLISHABLE_KEY = _env(
        "SUPABASE_PUBLISHABLE_KEY", "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "SUPABASE_ANON_KEY"
    )
    # Usada apenas por scripts administrativos (ex.: scripts/seed_demo.py), nunca no navegador.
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
