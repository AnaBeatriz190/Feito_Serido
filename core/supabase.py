"""
Clientes do Supabase usados pelo servidor.

Toda leitura e escrita passa pelo Flask, com a chave pública (publishable) e, quando há
login, com o token de acesso da pessoa. Assim as políticas de RLS do banco valem sempre:
o servidor nunca usa a chave secreta para atender requisições de usuários.

- public_client(): visitante anônimo (cache por processo, nunca faz login).
- user_client():   age em nome da pessoa logada (um por requisição).
- auth_client():   cliente descartável para operações de login/cadastro; guarda o
                   "code verifier" do PKCE na sessão do Flask para que os links de
                   confirmação e de recuperação de senha funcionem no servidor.
"""

from __future__ import annotations

from flask import current_app, g, session
from supabase import Client, ClientOptions, create_client
from supabase.lib.client_options import DEFAULT_HEADERS
from supabase_auth import SyncMemoryStorage, SyncSupportedStorage


class SupabaseNotConfigured(RuntimeError):
    """As variáveis SUPABASE_URL / SUPABASE_PUBLISHABLE_KEY não foram definidas."""


class FlaskSessionStorage(SyncSupportedStorage):
    """Armazena apenas o code verifier do PKCE dentro do cookie de sessão."""

    KEY = "_sb_pkce"

    def get_item(self, key: str) -> str | None:
        return (session.get(self.KEY) or {}).get(key)

    def set_item(self, key: str, value: str) -> None:
        data = dict(session.get(self.KEY) or {})
        data[key] = value
        session[self.KEY] = data

    def remove_item(self, key: str) -> None:
        data = dict(session.get(self.KEY) or {})
        data.pop(key, None)
        if data:
            session[self.KEY] = data
        else:
            session.pop(self.KEY, None)


def _credentials() -> tuple[str, str]:
    url = current_app.config.get("SUPABASE_URL")
    key = current_app.config.get("SUPABASE_PUBLISHABLE_KEY")
    if not url or not key:
        raise SupabaseNotConfigured(
            "Defina SUPABASE_URL e SUPABASE_PUBLISHABLE_KEY no arquivo .env."
        )
    return url, key


def _build(access_token: str | None = None, storage: SyncSupportedStorage | None = None) -> Client:
    url, key = _credentials()
    headers = dict(DEFAULT_HEADERS)
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    options = ClientOptions(
        headers=headers,
        auto_refresh_token=False,
        persist_session=False,
        storage=storage or SyncMemoryStorage(),
        flow_type="pkce",
    )
    return create_client(url, key, options=options)


def public_client() -> Client:
    client = current_app.extensions.get("supabase_public")
    if client is None:
        client = _build()
        current_app.extensions["supabase_public"] = client
    return client


def user_client() -> Client:
    """Cliente autenticado como a pessoa logada (ou anônimo, se não houver login)."""
    if "supabase_user" in g:
        return g.supabase_user
    auth = session.get("auth") or {}
    token = auth.get("access_token")
    client = _build(access_token=token) if token else public_client()
    g.supabase_user = client
    return client


def auth_client() -> Client:
    return _build(storage=FlaskSessionStorage())


def service_client() -> Client:
    """Cliente com a chave secreta. Uso exclusivo em scripts administrativos."""
    url = current_app.config.get("SUPABASE_URL")
    secret = current_app.config.get("SUPABASE_SECRET_KEY")
    if not url or not secret:
        raise SupabaseNotConfigured("Defina SUPABASE_URL e SUPABASE_SECRET_KEY no arquivo .env.")
    return create_client(url, secret, options=ClientOptions(auto_refresh_token=False, persist_session=False))
