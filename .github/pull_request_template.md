## O que muda

<!-- Descreva a mudança e o motivo. Se resolve uma tarefa do Jira, informe o código (ex.: FS-42). -->

## Tipo de mudança

- [ ] Nova funcionalidade (`feature/*`)
- [ ] Correção (`fix/*`)
- [ ] Correção urgente em produção (`hotfix/*`)
- [ ] Banco de dados (`supabase/schema.sql`)
- [ ] CI/CD, documentação ou dependências

## Como testar

<!-- Passo a passo para quem revisar conferir a mudança (páginas, usuários, dados de exemplo). -->

1.

## Checklist

- [ ] `pytest` passa localmente e adicionei/atualizei testes para o que mudou
- [ ] `pre-commit run --all-files` passa (ou `ruff check .` e `ruff format --check .`)
- [ ] Nenhuma credencial, `.env` ou dado pessoal real foi incluído
- [ ] Mudanças no banco foram aplicadas e testadas primeiro em **homologação**, nunca direto em produção
- [ ] O `schema.sql` continua idempotente (pode ser executado mais de uma vez)
- [ ] Atualizei a documentação (README / `docs/`) quando necessário

## Capturas de tela

<!-- Para mudanças visuais: antes e depois, no desktop e no celular. -->
