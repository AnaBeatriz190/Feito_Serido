"""
Health check pós-deploy: confirma que a aplicação está no ar e na versão esperada.

    python scripts/ci/health_check.py https://loja.example.com --expect-version v1.2.0
    python scripts/ci/health_check.py http://127.0.0.1:8000 --ready --attempts 5

Consulta /healthz (e /healthz/ready com --ready), com novas tentativas e intervalo crescente.
Sai com código 1 se a aplicação não responder "ok" ou estiver em outra versão: o workflow
de deploy usa essa falha para acionar o rollback.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlparse


def fetch(url: str, timeout: float) -> tuple[int, dict]:
    if urlparse(url).scheme not in ("http", "https"):
        raise ValueError("Apenas URLs http(s) são aceitas.")
    request = urllib.request.Request(url, headers={"User-Agent": "feito-health-check"})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310  # nosec B310 - esquema validado acima
            return response.status, json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        try:
            body = json.loads(error.read().decode("utf-8") or "{}")
        except json.JSONDecodeError:
            body = {}
        return error.code, body


def check(base_url: str, path: str, expect_version: str | None, timeout: float) -> str | None:
    """Retorna None se saudável; senão, o motivo da falha."""
    try:
        status, body = fetch(urljoin(base_url.rstrip("/") + "/", path.lstrip("/")), timeout)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
        return f"{path}: sem resposta válida ({type(error).__name__})"
    if status != 200 or body.get("status") != "ok":
        return f"{path}: HTTP {status}, status={body.get('status')!r}"
    if expect_version and body.get("version") != expect_version:
        return f"{path}: versão {body.get('version')!r}, esperada {expect_version!r}"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url", help="endereço base da aplicação")
    parser.add_argument("--expect-version", help="versão que deve estar publicada")
    parser.add_argument("--ready", action="store_true", help="também exige conexão com o Supabase (/healthz/ready)")
    parser.add_argument("--attempts", type=int, default=10)
    parser.add_argument("--delay", type=float, default=3.0, help="intervalo inicial entre tentativas (segundos)")
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    paths = ["/healthz"] + (["/healthz/ready"] if args.ready else [])
    delay = args.delay
    failure = None
    for attempt in range(1, args.attempts + 1):
        failure = next((f for p in paths if (f := check(args.url, p, args.expect_version, args.timeout))), None)
        if failure is None:
            print(f"OK: aplicação saudável (tentativa {attempt}).")
            return 0
        print(f"Tentativa {attempt}/{args.attempts}: {failure}")
        if attempt < args.attempts:
            time.sleep(delay)
            delay = min(delay * 1.5, 30)
    print(f"FALHA: health check não passou após {args.attempts} tentativas: {failure}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
