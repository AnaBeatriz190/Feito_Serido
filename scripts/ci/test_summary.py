"""
Gera um resumo em Markdown dos testes e da cobertura (exibido na página da execução do GitHub Actions).

    python scripts/ci/test_summary.py reports/junit.xml reports/coverage.xml

- Conta testes aprovados, reprovados, com erro, pulados e XFAIL.
- Lista cada teste XFAIL (falha conhecida e documentada) com o motivo, para que nunca fique escondido.
- Mostra a cobertura total, o mínimo exigido e os arquivos com menor cobertura.

Não decide se a pipeline passa: quem reprova é o próprio pytest (testes ou cobertura abaixo do mínimo).
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path
from xml.etree import ElementTree  # nosec B405 - lê apenas relatórios gerados pelo próprio CI

ROOT = Path(__file__).resolve().parents[2]


def _fail_under() -> float | None:
    try:
        config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        return float(config["tool"]["coverage"]["report"]["fail_under"])
    except (OSError, KeyError, ValueError):
        return None


def parse_junit(path: Path) -> dict:
    root = ElementTree.parse(path).getroot()  # noqa: S314  # nosec B314 - arquivo gerado pelo pytest
    stats = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0, "xfail": [], "failed": []}
    for case in root.iter("testcase"):
        stats["tests"] += 1
        name = f"{case.get('classname', '')}::{case.get('name', '')}"
        skipped = case.find("skipped")
        if case.find("failure") is not None:
            stats["failures"] += 1
            stats["failed"].append(name)
        elif case.find("error") is not None:
            stats["errors"] += 1
            stats["failed"].append(name)
        elif skipped is not None:
            if skipped.get("type") == "pytest.xfail":
                stats["xfail"].append((name, skipped.get("message", "")))
            else:
                stats["skipped"] += 1
    return stats


def parse_coverage(path: Path) -> tuple[float, list[tuple[str, float]]]:
    root = ElementTree.parse(path).getroot()  # noqa: S314  # nosec B314 - arquivo gerado pelo coverage
    total = float(root.get("line-rate", 0)) * 100
    files = []
    for package in root.iter("package"):
        # O coverage grava "account.py" dentro do pacote "routes": juntamos para "routes/account.py"
        prefix = package.get("name", ".").replace(".", "/")
        for cls in package.iter("class"):
            name = cls.get("filename", "?")
            if "/" not in name and prefix not in ("", "/"):
                name = f"{prefix}/{name}"
            files.append((name, float(cls.get("line-rate", 0)) * 100))
    return total, sorted(files, key=lambda item: item[1])


def render(junit: Path | None, coverage: Path | None) -> str:
    out = ["## Resultado dos testes", ""]
    if junit and junit.is_file():
        s = parse_junit(junit)
        passed = s["tests"] - s["failures"] - s["errors"] - s["skipped"] - len(s["xfail"])
        status = "✅ Todos os testes passaram" if not s["failed"] else "❌ Há testes reprovados"
        out += [
            f"**{status}**",
            "",
            "| Aprovados | Reprovados | Erros | Pulados | XFAIL (falha conhecida) | Total |",
            "|---:|---:|---:|---:|---:|---:|",
            f"| {passed} | {s['failures']} | {s['errors']} | {s['skipped']} | {len(s['xfail'])} | {s['tests']} |",
            "",
        ]
        if s["failed"]:
            out += ["### Testes reprovados", ""] + [f"- `{name}`" for name in s["failed"]] + [""]
        if s["xfail"]:
            out += [
                "### Testes XFAIL",
                "",
                "Falhas conhecidas e documentadas. Com `xfail_strict = true`, se um deles passar a funcionar "
                "(XPASS) a pipeline reprova até a marcação ser removida.",
                "",
            ]
            out += [f"- `{name}`: {reason or 'sem motivo informado'}" for name, reason in s["xfail"]] + [""]
        else:
            out += ["Nenhum teste marcado como XFAIL.", ""]
    else:
        out += ["⚠️ Relatório JUnit não encontrado (os testes podem não ter chegado a rodar).", ""]

    if coverage and coverage.is_file():
        total, files = parse_coverage(coverage)
        minimum = _fail_under()
        ok = minimum is None or total >= minimum
        mark = "✅" if ok else "❌"
        target = f" (mínimo exigido: {minimum:.0f}%)" if minimum is not None else ""
        out += [f"## Cobertura de código: {mark} {total:.2f}%{target}", ""]
        lowest = [item for item in files if item[1] < 100][:8]
        if lowest:
            out += ["| Arquivos com menor cobertura | Cobertura |", "|---|---:|"]
            out += [f"| `{name}` | {rate:.1f}% |" for name, rate in lowest] + [""]
        out += ["O relatório completo (HTML) está nos artefatos desta execução.", ""]
    return "\n".join(out)


def main(argv: list[str]) -> int:
    junit = Path(argv[0]) if len(argv) > 0 else None
    coverage = Path(argv[1]) if len(argv) > 1 else None
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(render(junit, coverage))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
