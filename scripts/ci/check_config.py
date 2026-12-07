"""
Valida a configuração de um ambiente antes do deploy (nunca imprime valores).

    python scripts/ci/check_config.py --environment production          # variáveis do processo
    python scripts/ci/check_config.py --environment development --env-file .env

Regras para staging e production:
  - SUPABASE_URL em https; SUPABASE_PUBLISHABLE_KEY presente e que NÃO seja chave secreta;
  - FLASK_SECRET_KEY com pelo menos 32 caracteres e diferente dos exemplos;
  - SESSION_COOKIE_SECURE=true e APP_URL em https (necessário para o health check do deploy);
  - SUPABASE_SECRET_KEY / SUPABASE_SERVICE_ROLE_KEY AUSENTES do servidor web.
Em development, faltas viram avisos (não reprovam) e a chave secreta é permitida (scripts/).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import (  # noqa: E402
    AppEnvironmentError,
    EnvironmentConfigurationError,
    require_app_environment,
    validate_supabase_project_identity,
    web_admin_credential_names,
)

ENVIRONMENTS = ("development", "staging", "production")
TRUE_VALUES = {"1", "true", "yes", "on", "sim"}
EXAMPLE_VALUES = {"", "changeme", "troque-me", "uma-frase-longa-e-aleatoria", "sua-chave", "secret"}


def _jwt_role(token: str) -> str | None:
    """Lê o campo "role" de um JWT legado do Supabase, sem validar assinatura."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        return json.loads(base64.urlsafe_b64decode(payload)).get("role")
    except (ValueError, json.JSONDecodeError):
        return None


def _https(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme == "https" and bool(parsed.netloc)


def validate(env: dict[str, str], environment: str) -> tuple[list[str], list[str]]:
    """Retorna (erros, avisos). Mensagens citam apenas nomes de variáveis."""
    problems: list[str] = []
    notes: list[str] = []
    required_problems: list[str] = []
    environment = environment.strip().lower()
    if environment not in ENVIRONMENTS:
        required_problems.append("Ambiente de validação inválido")

    try:
        configured_environment = require_app_environment(env.get("APP_ENV"))
    except AppEnvironmentError as error:
        configured_environment = ""
        required_problems.append(str(error))
    if configured_environment and configured_environment != environment:
        required_problems.append(
            f"APP_ENV={configured_environment} não corresponde ao ambiente {environment}"
        )

    def get(*names: str) -> str:
        return next((env[n].strip() for n in names if env.get(n, "").strip()), "")

    url = get("SUPABASE_URL", "NEXT_PUBLIC_SUPABASE_URL")
    key = get("SUPABASE_PUBLISHABLE_KEY", "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "SUPABASE_ANON_KEY")
    secret = get("FLASK_SECRET_KEY", "SECRET_KEY")

    if not url:
        problems.append("SUPABASE_URL não definida")
    elif not _https(url):
        problems.append("SUPABASE_URL precisa usar https://")

    if not key:
        problems.append("SUPABASE_PUBLISHABLE_KEY não definida")
    elif key.startswith("sb_secret_") or _jwt_role(key) == "service_role":
        problems.append("SUPABASE_PUBLISHABLE_KEY contém uma chave SECRETA: use a chave publishable (sb_publishable_)")

    if not secret:
        problems.append("FLASK_SECRET_KEY não definida")
    elif len(secret) < 32 or secret.lower() in EXAMPLE_VALUES:
        problems.append("FLASK_SECRET_KEY fraca: use pelo menos 32 caracteres aleatórios")

    if environment in ("staging", "production"):
        expected_ref_name = (
            "STAGING_PROJECT_REF" if environment == "staging" else "PRODUCTION_PROJECT_REF"
        )
        try:
            validate_supabase_project_identity(
                environment,
                url,
                expected_project_ref=get(expected_ref_name),
            )
        except EnvironmentConfigurationError as error:
            problems.append(str(error))

        # Em desenvolvimento ela pode existir no .env para os scripts administrativos (scripts/).
        admin_credentials = web_admin_credential_names(env)
        if admin_credentials:
            problems.append(
                "Credencial administrativa definida no servidor web "
                f"({', '.join(admin_credentials)}): ela ignora o RLS; "
                "use-a só em scripts administrativos"
            )
        if get("SESSION_COOKIE_SECURE").lower() not in TRUE_VALUES:
            problems.append("SESSION_COOKIE_SECURE precisa ser true (cookies só via HTTPS)")
        app_url = get("APP_URL")
        if not app_url:
            problems.append("APP_URL não definida (endereço público usado no health check)")
        elif not _https(app_url):
            problems.append("APP_URL precisa usar https://")
        return required_problems + problems, notes

    # development: os problemas viram avisos
    return required_problems, problems


def _load_env_file(path: str) -> dict[str, str]:
    from dotenv import dotenv_values

    return {k: v or "" for k, v in dotenv_values(path).items()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--environment", choices=ENVIRONMENTS, required=True)
    parser.add_argument("--env-file", help="lê as variáveis de um arquivo (ex.: .env) em vez do ambiente")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    env = _load_env_file(args.env_file) if args.env_file else dict(os.environ)
    problems, notes = validate(env, args.environment)
    for note in notes:
        print(f"AVISO: {note}")
    if problems:
        print(f"FALHA: configuração inválida para {args.environment}:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"OK: configuração de {args.environment} válida.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
