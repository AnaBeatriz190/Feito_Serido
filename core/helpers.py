"""Utilitários: formatação, status, mensagens de erro e upload de imagens."""

from __future__ import annotations

import re
import secrets
import unicodedata
import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import quote, urlparse

from flask import current_app, request, url_for
from postgrest.exceptions import APIError

# --------------------------------------------------------------------------- formatação


def brl(value) -> str:
    try:
        number = Decimal(str(value or 0))
    except InvalidOperation:
        number = Decimal(0)
    text = f"{number:,.2f}"
    return "R$ " + text.replace(",", "X").replace(".", ",").replace("X", ".")


def parse_price(value) -> Decimal | None:
    """Aceita "1.234,56", "1234,56", "1234.56" e "R$ 12,00". Valores negativos são inválidos."""
    if "-" in str(value or ""):
        return None
    text = re.sub(r"[^\d,.]", "", str(value or ""))
    if not text:
        return None
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        number = Decimal(text).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    return number if number > 0 else None


def parse_int(value, default: int | None = None, minimum: int | None = None, maximum: int | None = None):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    if minimum is not None and number < minimum:
        return default
    if maximum is not None and number > maximum:
        return default
    return number


def parse_decimal(value) -> Decimal | None:
    text = str(value or "").strip().replace(",", ".")
    if not text:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number > 0 else None


def format_date(value, with_time: bool = False) -> str:
    if not value:
        return ""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    return value.strftime("%d/%m/%Y %H:%M" if with_time else "%d/%m/%Y")


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")


def unique_slug(name: str) -> str:
    base = slugify(name)[:60] or "produto"
    return f"{base}-{secrets.token_hex(3)}"


def digits(value: str) -> str:
    return re.sub(r"\D", "", value or "")


def whatsapp_link(phone: str, message: str = "") -> str | None:
    number = digits(phone)
    if len(number) < 10:
        return None
    if not number.startswith("55"):
        number = "55" + number
    link = f"https://wa.me/{number}"
    return f"{link}?text={quote(message)}" if message else link


def initials(name: str) -> str:
    parts = [p for p in re.split(r"\s+", (name or "").strip()) if p]
    if not parts:
        return "FS"
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper()


# --------------------------------------------------------------------------- status

ORDER_STATUS = {
    "pending": ("Aguardando confirmação", "warning"),
    "confirmed": ("Confirmado", "info"),
    "shipped": ("Enviado", "accent"),
    "delivered": ("Entregue", "success"),
    "cancelled": ("Cancelado", "muted"),
}

PRODUCT_STATUS = {
    "published": ("Publicado", "success"),
    "draft": ("Rascunho", "muted"),
    "archived": ("Pausado", "warning"),
}

PAYMENT_METHODS = {"pix": "PIX", "cash": "Dinheiro", "card": "Cartão na entrega/retirada"}
DELIVERY_METHODS = {"pickup": "Retirada com a artesã", "delivery": "Entrega no endereço"}

NEXT_ITEM_STATUS = {
    "pending": [("confirmed", "Confirmar pedido"), ("cancelled", "Recusar")],
    "confirmed": [("shipped", "Marcar como enviado"), ("delivered", "Marcar como entregue"), ("cancelled", "Cancelar")],
    "shipped": [("delivered", "Marcar como entregue")],
}

BR_STATES = [
    "AC",
    "AL",
    "AP",
    "AM",
    "BA",
    "CE",
    "DF",
    "ES",
    "GO",
    "MA",
    "MT",
    "MS",
    "MG",
    "PA",
    "PB",
    "PR",
    "PE",
    "PI",
    "RJ",
    "RN",
    "RS",
    "RO",
    "RR",
    "SC",
    "SP",
    "SE",
    "TO",
]


def status_label(status: str, table: dict = ORDER_STATUS) -> str:
    return table.get(status, (status, "muted"))[0]


def status_tone(status: str, table: dict = ORDER_STATUS) -> str:
    return table.get(status, (status, "muted"))[1]


# --------------------------------------------------------------------------- erros

MISSING_SCHEMA_CODES = {"PGRST205", "PGRST202", "42P01", "42883"}


def is_missing_schema(error: Exception) -> bool:
    return isinstance(error, APIError) and str(getattr(error, "code", "")) in MISSING_SCHEMA_CODES


def error_message(error: Exception, fallback: str = "Não foi possível concluir a operação. Tente novamente.") -> str:
    """Mensagem amigável para erros do Supabase (as do banco já vêm em português)."""
    if isinstance(error, APIError):
        if error.code == "P0001" and error.message:
            return error.message
        if error.code == "23505":
            return "Este registro já existe."
        if error.code == "42501":
            return "Você não tem permissão para esta ação."
        current_app.logger.warning("Supabase API error: %s %s", error.code, error.message)
        return fallback
    message = str(getattr(error, "message", "") or error)
    translations = [
        (r"invalid login credentials", "E-mail ou senha incorretos."),
        (r"email not confirmed", "Confirme seu e-mail antes de entrar. Verifique sua caixa de entrada."),
        (r"user already registered", "Já existe uma conta com este e-mail. Entre ou recupere sua senha."),
        (r"password should be at least", "A senha precisa ter pelo menos 8 caracteres."),
        (r"same.*password|should be different", "A nova senha precisa ser diferente da anterior."),
        (
            r"rate limit|too many requests|security purposes",
            "Muitas tentativas seguidas. Aguarde um minuto e tente de novo.",
        ),
        (r"unable to validate email|invalid.*email", "Informe um e-mail válido."),
        (r"weak.*password|pwned", "Escolha uma senha mais forte."),
    ]
    for pattern, text in translations:
        if re.search(pattern, message, re.IGNORECASE):
            return text
    current_app.logger.warning("Erro do Supabase: %s", message)
    return fallback


# --------------------------------------------------------------------------- navegação


def safe_next(default_endpoint: str = "public.home") -> str:
    """Destino pós-login: só aceita caminhos internos (evita open redirect)."""
    target = request.values.get("next", "")
    parsed = urlparse(target)
    if target.startswith("/") and not target.startswith("//") and not parsed.netloc:
        return target
    return url_for(default_endpoint)


def back_url(default_endpoint: str = "public.home") -> str:
    referrer = request.referrer or ""
    parsed = urlparse(referrer)
    if parsed.netloc == request.host and parsed.path:
        return parsed.path + (f"?{parsed.query}" if parsed.query else "")
    return url_for(default_endpoint)


# --------------------------------------------------------------------------- imagens

IMAGE_SIGNATURES = {
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
}
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def detect_image_type(head: bytes) -> str | None:
    for mime, signatures in IMAGE_SIGNATURES.items():
        if any(head.startswith(sig) for sig in signatures):
            return mime
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


class ImageError(ValueError):
    pass


def upload_images(client, user_id: str, files) -> list[str]:
    """Valida e envia imagens ao Storage. Retorna as URLs públicas."""
    bucket = current_app.config["STORAGE_BUCKET"]
    limit = current_app.config["MAX_IMAGE_BYTES"]
    urls: list[str] = []
    for file in files:
        if not file or not file.filename:
            continue
        data = file.read()
        if not data:
            continue
        if len(data) > limit:
            raise ImageError(f'A imagem "{file.filename}" passa de {limit // (1024 * 1024)} MB.')
        mime = detect_image_type(data[:16])
        if not mime:
            raise ImageError(f'"{file.filename}" não é uma imagem JPG, PNG ou WebP válida.')
        path = f"{user_id}/{uuid.uuid4().hex}.{EXTENSIONS[mime]}"
        client.storage.from_(bucket).upload(path, data, {"content-type": mime, "cache-control": "31536000"})
        urls.append(client.storage.from_(bucket).get_public_url(path).rstrip("?"))
    return urls


def storage_path_from_url(url: str) -> str | None:
    marker = f"/object/public/{current_app.config['STORAGE_BUCKET']}/"
    if marker not in (url or ""):
        return None
    return url.split(marker, 1)[1].split("?", 1)[0]


def delete_images(client, urls: list[str]) -> None:
    paths = [p for p in (storage_path_from_url(u) for u in urls) if p]
    if not paths:
        return
    try:
        client.storage.from_(current_app.config["STORAGE_BUCKET"]).remove(paths)
    except Exception as error:  # imagem órfã não deve impedir a operação principal
        current_app.logger.warning("Falha ao remover imagens do Storage: %s", error)
