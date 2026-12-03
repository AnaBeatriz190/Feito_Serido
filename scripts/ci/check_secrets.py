"""
Verificações de segurança do repositório (rodam no CI e no pre-commit).

    python scripts/ci/check_secrets.py            # arquivos versionados
    python scripts/ci/check_secrets.py --history  # também todo o histórico do git

Falha (código de saída 1) quando encontra:
  1. arquivos .env, chaves privadas ou certificados versionados;
  2. .env fora do .gitignore;
  3. credenciais reais em qualquer arquivo versionado (chave secreta do Supabase,
     JWT de serviço, chave privada PEM, tokens do GitHub/AWS);
  4. referências à chave secreta / service_role no frontend (templates/ e static/);
  5. uso do cliente administrativo (service_client) em código que atende requisições.

Valores encontrados nunca são impressos por completo: apenas arquivo, linha e um prefixo mascarado.
Complementa o gitleaks (executado no GitHub Actions), sem depender de binários externos.
"""

from __future__ import annotations

import argparse
import re
import subprocess  # nosec B404 - usado apenas para chamar o git com argumentos fixos
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Placeholders documentados (ex.: sb_secret_xxxxxxxx no .env.example) são permitidos.
PLACEHOLDER = re.compile(r"^(x+|X+|\.+|\*+|<[^>]*>|your[-_].*|sua[-_].*|seu[-_].*)$")
# Valores fictícios usados em testes e documentação (ex.: sb_secret_FICTICIA_...).
FICTITIOUS = re.compile(r"ficticia|fict[ií]cio|fake|dummy|placeholder|exemplo|example", re.IGNORECASE)

SECRET_PATTERNS = {
    "Chave secreta do Supabase": re.compile(r"sb_secret_([A-Za-z0-9_\-]{8,})"),
    "JWT (chave legada anon/service_role do Supabase)": re.compile(
        r"eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"
    ),
    "Chave privada PEM": re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
    "Token do GitHub": re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}"),
    "Chave de acesso AWS": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
}

# O frontend (HTML/JS/CSS entregue ao navegador) nunca pode citar credenciais de servidor.
FRONTEND_DIRS = ("templates/", "static/")
FRONTEND_FORBIDDEN = re.compile(
    r"sb_secret_|SUPABASE_SECRET_KEY|SUPABASE_SERVICE_ROLE_KEY|service_role|service_client",
    re.IGNORECASE,
)

# Código que atende requisições (app.py, routes/) não pode usar o cliente com a chave secreta (ignora o RLS).
SERVICE_CLIENT_CALL = re.compile(r"\bservice_client\s*\(")

FORBIDDEN_FILES = re.compile(
    r"(^|/)(\.env(\..+)?|id_rsa|id_ed25519|.*\.pem|.*\.key|.*\.p12|.*\.pfx|credentials\.json)$"
)
ALLOWED_FILES = {".env.example"}
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".pdf", ".zip", ".gz", ".woff", ".woff2"}
SELF = "scripts/ci/check_secrets.py"


@dataclass(frozen=True)
class Finding:
    location: str
    rule: str
    preview: str = ""

    def __str__(self) -> str:
        suffix = f" ({self.preview})" if self.preview else ""
        return f"{self.location}: {self.rule}{suffix}"


def redact(value: str) -> str:
    return value[:10] + "…" if len(value) > 10 else "…"


def _is_placeholder(match: re.Match) -> bool:
    body = match.group(1) if match.groups() else match.group(0)
    return bool(PLACEHOLDER.match(body) or FICTITIOUS.search(body))


def scan_text(text: str, location: str) -> list[Finding]:
    """Procura credenciais em um texto. Retorna achados com valor mascarado."""
    findings = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for rule, pattern in SECRET_PATTERNS.items():
            for match in pattern.finditer(line):
                if _is_placeholder(match):
                    continue
                findings.append(Finding(f"{location}:{lineno}", rule, redact(match.group(0))))
    return findings


def check_frontend(path: str, text: str) -> list[Finding]:
    if not path.startswith(FRONTEND_DIRS):
        return []
    return [
        Finding(f"{path}:{lineno}", "Referência a credencial de servidor no frontend")
        for lineno, line in enumerate(text.splitlines(), start=1)
        if FRONTEND_FORBIDDEN.search(line)
    ]


def check_request_code(path: str, text: str) -> list[Finding]:
    if not (path == "app.py" or path.startswith("routes/")):
        return []
    return [
        Finding(f"{path}:{lineno}", "service_client() (chave secreta) usado em código de requisição")
        for lineno, line in enumerate(text.splitlines(), start=1)
        if SERVICE_CLIENT_CALL.search(line)
    ]


def check_file_name(path: str) -> list[Finding]:
    if path in ALLOWED_FILES or not FORBIDDEN_FILES.search(path):
        return []
    return [Finding(path, "Arquivo sensível versionado (remova com: git rm --cached <arquivo>)")]


def _git(*args: str) -> str:
    result = subprocess.run(  # nosec B603 B607 - comando fixo "git", sem shell
        ["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True
    )
    return result.stdout


def tracked_files() -> list[str]:
    return [p for p in _git("ls-files", "-z").split("\0") if p]


def env_is_ignored() -> bool:
    result = subprocess.run(  # nosec B603 B607 - comando fixo "git", sem shell
        ["git", "check-ignore", "-q", ".env"], cwd=ROOT, check=False
    )
    return result.returncode == 0


def scan_worktree() -> list[Finding]:
    findings: list[Finding] = []
    if not env_is_ignored():
        findings.append(Finding(".gitignore", "O arquivo .env não está no .gitignore"))
    for path in tracked_files():
        findings += check_file_name(path)
        file = ROOT / path
        if path == SELF or file.suffix.lower() in BINARY_SUFFIXES or not file.is_file():
            continue
        text = file.read_text(encoding="utf-8", errors="replace")
        findings += scan_text(text, path)
        findings += check_frontend(path, text)
        findings += check_request_code(path, text)
    return findings


def scan_history() -> list[Finding]:
    """Varre as linhas adicionadas em todos os commits de todas as branches."""
    findings: list[Finding] = []
    commit, path = "", ""
    log = _git("log", "--all", "-p", "--no-color", "--unified=0", "--format=commit %H")
    for line in log.splitlines():
        if line.startswith("commit "):
            commit = line.split()[1][:10]
        elif line.startswith("+++ b/"):
            path = line[6:]
        elif line.startswith("+") and not line.startswith("+++") and path != SELF:
            for finding in scan_text(line[1:], f"{commit}:{path}"):
                findings.append(Finding(finding.location.rsplit(":", 1)[0], finding.rule, finding.preview))
            if FORBIDDEN_FILES.search(path) and path not in ALLOWED_FILES and line[1:].strip():
                key = line[1:].split("=", 1)
                if len(key) == 2 and key[1].strip() and not PLACEHOLDER.match(key[1].strip()):
                    findings.append(Finding(f"{commit}:{path}", f"Valor em arquivo sensível ({key[0].strip()})"))
    return sorted(set(findings), key=str)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--history", action="store_true", help="também varre todo o histórico do git")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    findings = scan_worktree()
    if args.history:
        findings += scan_history()

    if findings:
        print(f"FALHA: {len(findings)} problema(s) de segurança encontrado(s):")
        for finding in findings:
            print(f"  - {finding}")
        print("\nSe uma credencial real foi versionada, ROTACIONE-A no painel do provedor: apagar o commit não basta.")
        return 1
    scope = "arquivos versionados e histórico" if args.history else "arquivos versionados"
    print(f"OK: nenhuma credencial ou violação de política encontrada ({scope}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
