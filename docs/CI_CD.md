# CI/CD do Feito no Seridó

Este documento explica como o projeto é testado, verificado e publicado automaticamente com o **GitHub Actions**, e o que ainda precisa ser configurado no painel do GitHub.

**Sumário**

1. [O que é CI/CD](#1-o-que-é-cicd)
2. [Visão geral da pipeline](#2-visão-geral-da-pipeline)
3. [Workflows](#3-workflows)
4. [Ferramentas](#4-ferramentas)
5. [Rodando as verificações no seu computador](#5-rodando-as-verificações-no-seu-computador)
6. [Testes e cobertura](#6-testes-e-cobertura)
7. [Testes e banco de dados](#7-testes-e-banco-de-dados)
8. [Segurança](#8-segurança)
9. [Ambientes, Secrets e Variables](#9-ambientes-secrets-e-variables)
10. [Deploy e rollback](#10-deploy-e-rollback)
11. [Versões e releases](#11-versões-e-releases)
12. [Estratégia de branches](#12-estratégia-de-branches)
13. [Proteção de branches](#13-proteção-de-branches)
14. [Manutenção automatizada](#14-manutenção-automatizada)
15. [Solução de problemas](#15-solução-de-problemas)
16. [Adicionando testes e verificações](#16-adicionando-testes-e-verificações)
17. [Pendências conhecidas (dívida técnica)](#17-pendências-conhecidas-dívida-técnica)
18. [Configurações manuais pendentes](#18-configurações-manuais-pendentes)

---

## 1. O que é CI/CD

- **CI, Integração Contínua:** a cada envio de código (push ou Pull Request), um servidor do GitHub baixa o projeto, instala as dependências e roda testes e verificações. Se algo quebrar, o problema aparece em minutos, antes de chegar à `main`.
- **CD, Entrega Contínua:** uma versão aprovada pode ser empacotada e publicada de forma automática e repetível, com validações, health check e possibilidade de rollback. Aqui a publicação em produção é **sempre disparada manualmente** e exige aprovação.

Os servidores do GitHub Actions são gratuitos e sem limite de minutos para repositórios públicos, como este.

## 2. Visão geral da pipeline

```text
 push / Pull Request
        │
        ├── CI ─────────── Qualidade de código ── Ruff, formatação, sintaxe Python/JS, YAML, actionlint
        │                  Testes (3.11 e 3.13) ── pytest + cobertura (mínimo 75%) + relatórios
        │
        └── Security ───── Credenciais ── política do repositório + gitleaks (histórico completo)
                           Código ─────── Bandit
                           Dependências ─ pip-audit

 tag vX.Y.Z ── Release ── CI + Security ── Build (gunicorn + health check) ── Release no GitHub

 manual ────── Deploy ─── validação ── CI + Security ── Build ── [aprovação] ── publicar ── health check
                                                                                   └─ falhou? rollback
```

## 3. Workflows

Todos ficam em `.github/workflows/`.

| Workflow | Arquivo | Quando roda | O que faz |
|---|---|---|---|
| **CI** | `ci.yml` | Push na `main`/`develop`, todo Pull Request, manual | Qualidade de código e testes com cobertura |
| **Security** | `security.yml` | Push na `main`/`develop`, todo PR, toda segunda-feira, manual | Credenciais expostas, Bandit, dependências vulneráveis |
| **Build** | `build.yml` | Chamado pelo Deploy e pela Release | Instala dependências de produção, checa conflitos, sobe a aplicação com gunicorn, faz o health check e gera o pacote versionado |
| **Deploy** | `deploy.yml` | Somente manual | Publica uma versão em `staging` ou `production` (publicação real **desativada** até a hospedagem ser definida) |
| **Release** | `release.yml` | Push de tag `vX.Y.Z` | Testa, empacota e cria a Release no GitHub com notas automáticas |
| **Integration (staging)** | `integration.yml` | Somente manual | Testes de RLS e permissões contra o Supabase de homologação |

**Por que o CI não roda em todo push de qualquer branch?** Para não duplicar execuções: quando uma branch tem um PR aberto, cada push dispararia duas vezes. O CI roda:

- em todo **Pull Request** (inclusive em rascunho/draft);
- em push na `main` e na `develop`;
- **manualmente em qualquer branch**: Actions → CI → *Run workflow* → escolha a branch.

Dica: abra o PR como **Draft** logo no início do trabalho para receber o CI a cada push.

**Execuções obsoletas:** um novo push no mesmo PR cancela a execução anterior (`concurrency`). Execuções da `main` nunca são canceladas, e deploys nunca são cancelados: o seguinte espera na fila.

## 4. Ferramentas

| Ferramenta | Para quê | Configuração |
|---|---|---|
| **pytest** + **pytest-cov** | Testes automatizados e cobertura de código | `pytest.ini`, `pyproject.toml` (`[tool.coverage]`) |
| **Ruff** | Lint (erros, imports, armadilhas, regras de segurança) e formatação | `pyproject.toml` (`[tool.ruff]`) |
| **Bandit** | Vulnerabilidades no código Python | `pyproject.toml` (`[tool.bandit]`) |
| **pip-audit** | Dependências com vulnerabilidades conhecidas (CVEs) | `requirements*.txt` |
| **gitleaks** | Credenciais no código e em todo o histórico do git (somente no GitHub Actions) | `.gitleaks.toml` |
| **check_secrets.py** | Política do repositório: `.env` versionado, credenciais, chave secreta no frontend, cliente administrativo em rotas | `scripts/ci/check_secrets.py` |
| **yamllint** | Sintaxe e estilo dos arquivos YAML | `.yamllint.yml` |
| **actionlint** + **shellcheck** | Erros nos workflows e nos scripts de shell embutidos neles | — |
| **node --check** | Sintaxe dos arquivos JavaScript | — |
| **pre-commit** | Roda as verificações rápidas antes de cada commit | `.pre-commit-config.yaml` |
| **Dependabot** | PRs semanais de atualização de dependências e Actions | `.github/dependabot.yml` |

As versões das ferramentas ficam **fixas** em `requirements-dev.txt`, para que a máquina local e o GitHub Actions deem exatamente o mesmo resultado. As GitHub Actions usadas são todas oficiais (`actions/*`) e estão fixadas pelo **hash do commit**, com a versão em comentário, o que protege contra alterações maliciosas em tags. O Dependabot mantém hashes e comentários atualizados.

## 5. Rodando as verificações no seu computador

Instalação, uma vez, no PowerShell do VS Code, na raiz do projeto:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pre-commit install          # passa a verificar automaticamente a cada commit
```

> Se o PowerShell bloquear o `Activate.ps1`, rode uma vez: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

Os mesmos comandos do CI, com o ambiente virtual ativado:

| Verificação | Comando |
|---|---|
| Tudo de uma vez (rápido) | `pre-commit run --all-files` |
| Testes | `pytest` |
| Testes + cobertura + relatórios | `pytest --junitxml=reports/junit.xml --cov --cov-report=term-missing:skip-covered --cov-report=xml --cov-report=html` |
| Lint | `ruff check .` |
| Corrigir automaticamente o que for seguro | `ruff check --fix .` |
| Conferir formatação | `ruff format --check .` |
| Formatar | `ruff format .` |
| Segurança do código | `bandit -c pyproject.toml -r .` |
| Dependências vulneráveis | `pip-audit -r requirements-dev.txt` |
| Credenciais e política do repositório | `python scripts/ci/check_secrets.py --history` |
| YAML e workflows | `yamllint --strict .` e `actionlint` |
| Sintaxe JavaScript | `node --check static/js/app.js` |
| Validar o seu `.env` (sem mostrar valores) | `python scripts/ci/check_config.py --environment development --env-file .env` |

Observações:

- O pre-commit precisa das ferramentas do ambiente virtual. Faça os commits pelo terminal com o `.venv` ativado. Se o botão de commit do VS Code reclamar que não encontrou `ruff`, selecione o interpretador `.venv` (Ctrl+Shift+P → *Python: Select Interpreter*) e reabra o VS Code.
- O pre-commit verifica só os arquivos do commit. Para conferir o projeto inteiro, use `pre-commit run --all-files`.
- O gitleaks roda apenas no GitHub Actions. Localmente, o `check_secrets.py` cobre as credenciais do Supabase, JWTs, chaves privadas e tokens.

## 6. Testes e cobertura

### Interpretando o resultado

Na página da execução (Actions → escolha a execução), o **Summary** mostra:

- tabela com aprovados, reprovados, erros, pulados e **XFAIL**;
- lista dos testes reprovados e dos XFAIL, com o motivo;
- cobertura total, o mínimo exigido e os arquivos com menor cobertura.

A pipeline **reprova** quando:

- algum teste falha ou dá erro;
- a cobertura fica abaixo de `fail_under` (`pyproject.toml`);
- um teste marcado como `xfail` passa a funcionar (**XPASS**).

### Testes XFAIL

`@pytest.mark.xfail(reason="...")` marca uma **falha conhecida e documentada**: o teste roda, falha como esperado e não reprova a pipeline, mas aparece no terminal (`-ra`) e no resumo do Actions com o motivo. Hoje não há nenhum teste XFAIL.

Com `xfail_strict = true` (`pytest.ini`), se o bug for corrigido e o teste começar a passar, a pipeline reprova até alguém remover a marcação. Assim a marcação nunca esconde uma regressão futura.

Regras:

- sempre informe um `reason` com o problema ou o código da tarefa no Jira;
- nunca use `xfail` para esconder um teste que acabou de quebrar: corrija o código ou o teste;
- não use `xfail` sem motivo, nem `skip` em vez de `xfail`.

### Relatórios de cobertura

Cada execução do CI publica o artefato **relatorio-testes-python-3.13** (e `-3.11`), com:

- `htmlcov/index.html`: relatório navegável, linha a linha, do que é e do que não é testado;
- `coverage.xml`: formato padrão, aceito por ferramentas externas;
- `junit.xml`: resultado de cada teste.

Para baixar: Actions → execução → seção **Artifacts**. Abra `htmlcov/index.html` no navegador. Os artefatos ficam disponíveis por **14 dias**.

Localmente: rode o comando com cobertura da seção 5 e abra `reports\htmlcov\index.html`.

### Meta de cobertura

| Fase | Mínimo (`fail_under`) | Foco |
|---|---|---|
| Atual | **75%** (cobertura real: 76,40%) | — |
| 1 | 80% | `routes/account.py` (62%): callback de e-mail, nova senha, perfil, "virar artesã" |
| 2 | 85% | `routes/painel.py` (63%): perfil da loja, upload, pedidos em lote; `routes/public.py` (69%) |
| 3 | 90% | `core/supabase.py` e caminhos de erro de `routes/shop.py` |

Para subir a exigência, altere `fail_under` em `pyproject.toml` **no mesmo PR que adiciona os testes**. Nunca reduza o valor para fazer a pipeline passar: escreva os testes que faltam. Testes devem verificar comportamento (resultado, efeito, mensagem), e não apenas executar linhas.

## 7. Testes e banco de dados

### Suíte padrão: totalmente isolada

A pasta `tests/` **nunca acessa um banco real**:

- o `tests/conftest.py` define `FEITO_SKIP_DOTENV=1` antes de importar a aplicação, então o `.env` real **não é carregado**, e remove do ambiente qualquer variável sensível (`SUPABASE_*`, `FLASK_SECRET_KEY`);
- toda chamada para criar um cliente Supabase é bloqueada: se algum código tentar, o teste falha com "Acesso real ao Supabase proibido nos testes";
- o banco é simulado com mocks (fixtures `sb` e `query`);
- o teste `test_real_credentials_are_not_loaded` garante que essas proteções continuam funcionando.

Nenhum usuário, produto, pedido ou arquivo real é criado, alterado ou excluído pelos testes, nem localmente nem no CI. O CI não tem acesso a nenhuma credencial.

### Testes de integração (homologação)

A pasta `integration_tests/` tem testes que acessam um **projeto Supabase exclusivo de homologação**. Eles ficam fora da suíte padrão e só rodam com `pytest integration_tests -m integration` ou pelo workflow **Integration (staging)**. As travas do `integration_tests/conftest.py`:

- exigem `SUPABASE_TEST_ENVIRONMENT=staging`;
- usam variáveis próprias (`INTEGRATION_*`), nunca o `.env` da aplicação;
- **recusam a execução** se a URL for igual a `PRODUCTION_SUPABASE_URL` ou se for usada a chave secreta;
- sem configuração, os testes são **pulados** (não falham).

Os testes atuais verificam o RLS para visitantes e são somente leitura (as tentativas de escrita **devem** ser bloqueadas). O `integration_tests/README.md` lista os próximos testes recomendados: RLS com usuários autenticados, funções de pedido, transições de status, idempotência das migrations e integridade dos dados.

O harness de concorrência SQL em `staging_tests/order_sql_concurrency.py` é executado somente por comando manual, conforme `staging_tests/README.md`; não é coletado pelo `pytest` padrão nem executado pelos workflows. Ele pode criar e limpar fixtures e exige validação explícita do projeto Staging. `tests/test_staging_postgres_preflight.py` é uma suíte simulada separada: valida os bloqueios de ambiente/URI sem abrir conexão.

> **Nunca rode migrations, o `seed_demo.py` ou testes de integração contra o banco de produção.** Mudanças no `supabase/schema.sql` devem ser aplicadas e testadas primeiro no projeto de homologação.

## 8. Segurança

| Risco | Proteção |
|---|---|
| `.env` versionado | `.gitignore` + `check_secrets.py` (CI e pre-commit) |
| Credencial no código ou no histórico | `check_secrets.py --history` + gitleaks com regras do Supabase |
| Chave secreta do Supabase no frontend | `check_secrets.py` proíbe referências em `templates/` e `static/`; o teste `test_secret_key_never_reaches_html` confirma que a chave não aparece nas páginas |
| Rotas usando a chave que ignora o RLS | `check_secrets.py` proíbe `service_client()` em `app.py` e `routes/` |
| Chave secreta no servidor web | `check_config.py` reprova o deploy se `SUPABASE_SECRET_KEY` estiver definida |
| Depurador ativo em produção | `debug` só em `APP_ENV=development`; produção usa gunicorn |
| Configuração insegura em produção | a aplicação **recusa iniciar** em `staging`/`production` sem `FLASK_SECRET_KEY` ou sem `SESSION_COOKIE_SECURE=true` |
| Dependência vulnerável | pip-audit em todo PR e toda semana + Dependabot |
| Código vulnerável | Bandit + regras `S` do Ruff |
| Workflow com permissões demais | `permissions: contents: read` em todos; `contents: write` só no job que cria a Release |
| Código de fork com acesso a segredos | nenhum workflow usa `pull_request_target`; CI e Security não usam segredos; Deploy e Integration são apenas manuais e protegidos por ambiente |
| Segredos nos logs | o GitHub mascara Secrets; os scripts nunca imprimem valores; o gitleaks roda com `--redact` |
| Action adulterada | Actions oficiais fixadas por hash de commit; gitleaks baixado com verificação de checksum |

**Se uma credencial vazar:** apagar o commit **não** resolve, porque ela continua em clones, forks e caches. Primeiro **rotacione a chave** no painel do Supabase (Project Settings → API Keys); só depois limpe o histórico, se necessário.

## 9. Ambientes, Secrets e Variables

| Ambiente | Onde roda | Banco | Credenciais |
|---|---|---|---|
| **Development** | Computador de cada desenvolvedor | Supabase de desenvolvimento ou de homologação | `APP_ENV=development` e `.env` local (nunca versionado) |
| **Staging** | Hospedagem de homologação | **Projeto Supabase de homologação** (separado) | `APP_ENV=staging`, `STAGING_PROJECT_REF` e ambiente `staging` do GitHub |
| **Production** | Hospedagem usada pelos clientes | **Projeto Supabase de produção** (o atual, com os produtos reais) | `APP_ENV=production`, `PRODUCTION_PROJECT_REF` e ambiente `production` do GitHub |

`APP_ENV` é obrigatório: a aplicação e `check_config.py` recusam variável ausente ou inválida. Em Staging e Production, configure também a referência esperada independente da URL (`STAGING_PROJECT_REF` ou `PRODUCTION_PROJECT_REF`). A validação aceita somente `https://<referência>.supabase.co` e não deriva a referência da própria URL. Configure os valores a partir do painel do projeto correto; não reutilize a referência de outro ambiente. O pipeline de testes/build define `APP_ENV=test`. O Compose local lê `.env` e recusa qualquer ambiente diferente de Development; Staging/Production usam a imagem com variáveis injetadas, sem arquivo `.env` dentro do contêiner.

> Recomendação: crie um segundo projeto no Supabase para homologação (o plano gratuito permite dois projetos ativos) e aplique nele o `supabase/schema.sql`. Assim, testes e experimentos nunca tocam os dados dos clientes.

### Criando os ambientes

GitHub → **Settings → Environments → New environment**:

**`staging`**
- Variables: `SUPABASE_URL` (URL do projeto de homologação), `STAGING_PROJECT_REF` (referência independente do projeto), `APP_URL` (endereço público da homologação) e `DEPLOY_ENABLED` (`false` até existir hospedagem)
- Secrets: `SUPABASE_PUBLISHABLE_KEY` (chave publishable da homologação) e `FLASK_SECRET_KEY` (gere com `python -c "import secrets; print(secrets.token_hex(32))"`)

**`production`**
- Mesmas Variables e Secrets, com os valores de produção e `PRODUCTION_PROJECT_REF` independente de Staging (outra `FLASK_SECRET_KEY`, diferente da de homologação)
- **Required reviewers:** marque as pessoas autorizadas a aprovar publicações
- **Prevent self-review:** ativado (quem dispara o deploy não pode aprová-lo sozinho, se houver mais de um revisor)
- **Deployment branches and tags:** *Selected branches and tags* → `main` e a regra de tag `v*`

**Variável de repositório** (Settings → Secrets and variables → Actions → *Variables*):
- `PRODUCTION_SUPABASE_URL`: URL do projeto de produção. Não é segredo; serve de trava para os testes de integração nunca rodarem em produção.

Por que a chave publishable é guardada como *Secret*, se ela é pública? Para que ela nunca seja impressa nos logs e para manter o padrão de que credenciais vivem em Secrets.

**Nunca** cadastre `SUPABASE_SECRET_KEY`, `SUPABASE_SERVICE_ROLE_KEY` ou outras credenciais administrativas no ambiente do servidor web: o startup e `check_config.py` as recusam em Staging/Production. Scripts administrativos podem receber, como um conjunto completo, as variáveis injetadas do ambiente selecionado ou ler somente o arquivo `.env.staging`/`.env.production` correspondente. Não combinam variáveis de processo com arquivo e nunca recorrem ao `.env` genérico. Arquivos locais de ambiente não devem ser versionados.

`scripts/seed_demo.py` contém dados fictícios e só aceita `APP_ENV=staging`; não há opção para liberá-lo em Production. `scripts/cadastrar_produtores.py` exige Staging ou Production explícitos e, em Production, a opção `--allow-production-writes`. Essa opção é uma confirmação adicional, não substitui a validação do ambiente e da fonte de configuração.

## 10. Deploy e rollback

### Estado atual

O projeto **ainda não tem plataforma de hospedagem definida**. Por isso o workflow **Deploy** executa tudo o que não depende dela: validação da solicitação, testes, segurança, build com teste de inicialização, verificação de integridade do pacote, validação da configuração e registro da versão. O passo **Publicar** fica **desativado** (`DEPLOY_ENABLED` diferente de `true`), e, se for ativado sem implementação, ele falha de propósito, em vez de fingir que publicou.

### Como fazer um deploy

1. Actions → **Deploy** → **Run workflow**.
2. Escolha o ambiente (`staging` ou `production`) e a `ref`: `main` ou uma tag `vX.Y.Z`. Produção aceita somente `main` ou tags de release.
3. Testes, segurança e build rodam primeiro. Qualquer falha impede a publicação.
4. Em `production`, o GitHub pede a **aprovação** de um revisor autorizado.
5. Depois da publicação, o **health check** confere se a aplicação responde em `/healthz` e `/healthz/ready` e se a versão no ar é a esperada.
6. O resumo da execução e a aba **Environments** registram a versão, o commit e quem publicou.

Dois deploys no mesmo ambiente nunca rodam ao mesmo tempo: o segundo espera na fila.

### Como fazer um rollback

O rollback é **publicar novamente a última versão estável**:

1. Descubra a última versão estável em **Releases** ou na aba **Environments** (histórico de deploys).
2. Actions → **Deploy** → **Run workflow**, com o ambiente e, em `ref`, a tag estável (ex.: `v1.2.0`).

Quando a plataforma for definida, implemente também o passo **Rollback** do `deploy.yml` com a API dela (por exemplo, reativar o deploy anterior), para que a reversão seja automática quando o health check falhar.

### Para ativar a publicação real (quando a hospedagem for escolhida)

Qualquer plataforma que rode Python com gunicorn serve (Render, Railway, Fly.io, uma VPS etc.). Prefira uma com plano gratuito ou de baixo custo e HTTPS automático.

1. Implemente o passo **Publicar** no `deploy.yml` para a plataforma escolhida, usando o pacote `dist/*.tar.gz` ou a integração com o GitHub dela. Credenciais da plataforma vão para os Secrets do ambiente.
2. Configure na plataforma:
   - comando de início: `gunicorn --bind 0.0.0.0:$PORT --workers 2 app:app`;
   - variáveis: `APP_ENV` (`staging` ou `production`), a referência independente (`STAGING_PROJECT_REF` ou `PRODUCTION_PROJECT_REF`), `APP_VERSION`, `TRUST_PROXY=1`, `SESSION_COOKIE_SECURE=true`, `FLASK_SECRET_KEY`, `SUPABASE_URL` e `SUPABASE_PUBLISHABLE_KEY`.
3. No Supabase de cada ambiente: Authentication → URL Configuration → `Site URL` = `APP_URL`, e adicione `APP_URL/conta/callback` às Redirect URLs.
4. Preencha `APP_URL` e mude `DEPLOY_ENABLED` para `true` no ambiente.
5. Faça o primeiro deploy em `staging`, valide e só então em `production`.

### Health checks da aplicação

| Endereço | Verifica | Uso |
|---|---|---|
| `/healthz` | O processo está no ar (não acessa o banco) | Monitoramento e verificação da plataforma |
| `/healthz/ready` | O servidor consegue consultar o Supabase | Health check pós-deploy |

As respostas trazem `status`, `version` e `environment`, sem detalhes de erro nem dados internos.

## 11. Versões e releases

As versões seguem o **versionamento semântico**: `vMAIOR.MENOR.CORREÇÃO`.

- `v1.0.0` → `v1.0.1`: correção, sem mudar o comportamento esperado;
- `v1.0.0` → `v1.1.0`: funcionalidade nova, compatível;
- `v1.0.0` → `v2.0.0`: mudança incompatível (ex.: o banco precisa de migração manual).

Para criar uma release a partir da `main` atualizada:

```powershell
git checkout main
git pull
git tag v1.0.0
git push origin v1.0.0
```

O workflow **Release** testa, empacota e cria a Release no GitHub com notas geradas a partir dos PRs e o pacote anexado (`.tar.gz` + `.sha256`). Builds fora de release recebem a versão `sha-<commit>`. A versão no ar aparece em `/healthz`.

## 12. Estratégia de branches

### Situação atual

| Branch | Situação (01/12/2026) |
|---|---|
| `main` | Versão atual do site, com CI/CD |
| `rudson` | Igual à `main` |
| `beatriz` | 7 commits atrás da `main`, sem trabalho novo |
| `mamede` | 27 commits atrás da `main`, sem trabalho novo |
| `jose-mamede` | 6 atrás e **1 commit à frente** ("refatora templates para base.html"), feito sobre o site antigo; vai conflitar com os templates novos |

Hoje cada pessoa trabalha em uma branch com o próprio nome, e as alterações chegam à `main` por Pull Request ou por push direto.

### Proposta

| Branch | Uso | Origem → destino |
|---|---|---|
| `main` | Produção: sempre estável e publicável | recebe PRs |
| `develop` | Integração e homologação (opcional, recomendada quando existir o ambiente de staging) | `main` → PRs para `main` |
| `feature/<descricao>` | Nova funcionalidade (ex.: `feature/frete-correios`) | `main` (ou `develop`) → PR |
| `fix/<descricao>` | Correção que não é urgente | `main` (ou `develop`) → PR |
| `hotfix/<descricao>` | Correção urgente em produção | `main` → PR para `main` (e depois sincronizar a `develop`) |
| `<nome>` (ex.: `rudson`) | Branches pessoais continuam permitidas, como já é costume do time | `main` → PR |

Fluxo recomendado para o tamanho atual do time:

1. Atualize a sua branch: `git checkout main`, `git pull` e depois `git checkout -b feature/minha-mudanca` (ou `git merge main` na sua branch pessoal).
2. Faça commits pequenos e frequentes; abra o PR como **Draft** cedo para receber o CI.
3. Quando estiver pronto, marque o PR como *Ready for review*. O CI precisa passar e outra pessoa precisa aprovar.
4. Faça o merge pelo GitHub, de preferência com **Squash and merge** (histórico limpo na `main`).
5. Apague a branch de feature depois do merge (o GitHub oferece o botão). As branches pessoais podem continuar existindo.

Quando o ambiente de staging existir, crie a `develop` a partir da `main`, aponte os PRs de funcionalidade para ela e publique a `develop` em staging. A `main` passa a receber apenas PRs da `develop` (releases) e `hotfix/*`.

> Branches não foram criadas, renomeadas nem apagadas. Sobre a `jose-mamede`: o commit pendente refatora os templates antigos, que foram substituídos. Recomenda-se conversar com o autor antes de qualquer merge.

## 13. Proteção de branches

GitHub → **Settings → Rules → Rulesets → New ruleset → New branch ruleset**:

1. **Ruleset name:** `Proteção da main`; **Enforcement status:** *Active*.
2. **Target branches:** *Add target* → *Include default branch* (a `main`). Repita depois para a `develop`, quando ela existir.
3. **Bypass list:** deixe vazia (nem administradores pulam as regras). Se precisar de uma saída de emergência, adicione só o dono do repositório, com o modo *For pull requests only*.
4. Marque:
   - **Restrict deletions:** impede apagar a `main`;
   - **Block force pushes:** impede reescrever o histórico;
   - **Require a pull request before merging:**
     - *Required approvals*: **1**;
     - *Dismiss stale pull request approvals when new commits are pushed*;
     - *Require approval of the most recent reviewable push*;
     - *Require conversation resolution before merging*: todas as discussões precisam estar resolvidas;
   - **Require status checks to pass:**
     - *Require branches to be up to date before merging*: o PR precisa estar atualizado com a `main`, ou seja, sem conflitos;
     - adicione os checks: `Qualidade de código`, `Testes (Python 3.11)`, `Testes (Python 3.13)`, `Credenciais expostas`, `Análise de código (Bandit)` e `Dependências vulneráveis (pip-audit)`;
   - **Require linear history** (opcional; combina com *Squash and merge*).
5. **Create**.

Os nomes dos checks só aparecem na busca depois que os workflows rodaram ao menos uma vez (abra um PR qualquer para isso).

Importante: depois disso, **push direto na `main` deixa de funcionar** (inclusive `git push origin rudson:main`). Toda mudança passa por Pull Request.

Também em **Settings → General → Pull Requests**: deixe só *Allow squash merging* (opcional) e marque *Automatically delete head branches*.

## 14. Manutenção automatizada

- **Dependabot** (`.github/dependabot.yml`): toda segunda-feira, abre PRs agrupados (produção, ferramentas, testes e Actions), com no máximo 5 PRs de pip abertos ao mesmo tempo. Cada PR passa pelo CI; revise e faça o merge se estiver verde. Alertas de segurança chegam imediatamente, fora do agendamento.
- **pre-commit**: as verificações rápidas antes de cada commit.
- **Template de PR** (`.github/pull_request_template.md`): checklist de testes, segurança e banco.
- **Artefatos**: relatórios de teste por 14 dias, pacotes de build por 30 dias, além dos anexos permanentes das Releases.
- **Security semanal**: novas CVEs são detectadas mesmo sem mudança no código.
- **Consumo**: repositório público, então os minutos são gratuitos. O CI usa cache do pip, cancela execuções obsoletas e não roda duas vezes no mesmo commit.

## 15. Solução de problemas

| Falha | Causa provável | Solução |
|---|---|---|
| `Ruff (formatação)` | Código fora do padrão | `ruff format .` e commit |
| `Ruff (lint)` | Erro apontado com arquivo e linha | `ruff check --fix .`; o resto, corrija à mão. Em falso positivo comprovado, use `# noqa: REGRA` com justificativa no comentário |
| Testes reprovados | Regressão ou teste desatualizado | Rode `pytest -x` localmente e leia o primeiro erro |
| `Required test coverage of 75% not reached` | Código novo sem testes | Escreva testes para o código novo; não reduza o `fail_under` |
| `XPASS(strict)` | Um bug marcado como `xfail` foi corrigido | Remova o `@pytest.mark.xfail` do teste |
| `Credenciais expostas` | Possível segredo versionado | Veja o arquivo e a linha no log (o valor aparece mascarado). Se for real, **rotacione a chave** no Supabase antes de tudo. Se for fictício, use um valor claramente falso (com "ficticia" ou "fake" no texto) |
| `pip-audit` | Dependência com CVE | Atualize a versão em `requirements*.txt` (ou aceite o PR do Dependabot) |
| `Bandit` | Padrão inseguro | Corrija; em falso positivo, `# nosec BXXX` com justificativa |
| `actionlint` / `yamllint` | Erro no workflow ou no YAML | A mensagem indica a linha; rode localmente antes de enviar |
| `pip check` no build | Dependências incompatíveis | Ajuste as faixas de versão em `requirements.txt` |
| Health check do build | A aplicação não sobe com gunicorn | Rode `python app.py` e veja o erro de importação ou configuração |
| Deploy: `Produção só aceita a branch main ou uma tag` | `ref` inválida | Use `main` ou `vX.Y.Z` |
| Deploy aguardando aprovação | Regra do ambiente `production` | Um revisor aprova em Actions → execução → *Review deployments* |
| Checks não aparecem na proteção de branch | Workflow ainda não rodou | Abra um PR para que os checks sejam registrados |
| pre-commit: `ruff` não encontrado | Ambiente virtual não ativado | Ative o `.venv` ou selecione o interpretador correto no VS Code |

## 16. Adicionando testes e verificações

- **Testes unitários:** crie `tests/test_<assunto>.py`. Use as fixtures `client`, `login_as`, `sb` e `product` do `tests/conftest.py`. Nunca crie clientes Supabase reais (o conftest bloqueia).
- **Testes de integração:** crie em `integration_tests/` e siga as regras do `integration_tests/README.md`: somente homologação, dados com prefixo identificável e limpeza ao final.
- **Nova ferramenta:** adicione a versão fixa em `requirements-dev.txt`, a configuração em `pyproject.toml` (quando possível), um step no job adequado do `ci.yml` ou do `security.yml` e um hook `local` no `.pre-commit-config.yaml`. Atualize as tabelas deste documento.
- **Novo check obrigatório:** depois que o step rodar uma vez, adicione o nome do job à proteção de branch (seção 13).

## 17. Pendências conhecidas (dívida técnica)

Classificadas por gravidade. Itens corrigidos durante a implantação do CI/CD estão marcados com ✅.

| Gravidade | Item | Situação |
|---|---|---|
| ✅ Alta | `app.py` rodava o Flask com `debug=True` incondicional: em produção, o depurador do Werkzeug permite executar código remotamente (Bandit B201) | Corrigido: depurador só em `APP_ENV=development`, servidor de produção é o gunicorn |
| ✅ Média | Os testes carregavam o `.env` real para a memória do processo (as chaves não eram usadas, mas ficavam acessíveis) | Corrigido: `FEITO_SKIP_DOTENV` + limpeza das variáveis no `conftest.py` |
| ✅ Média | Ausência de servidor WSGI de produção e de health check | Corrigido: gunicorn (Linux) + `/healthz` e `/healthz/ready` |
| ✅ Baixa | Atributo `class` dos ícones SVG não era escapado | Corrigido (defesa em profundidade; os valores vêm dos templates) |
| Média | Sem cabeçalho `Content-Security-Policy` (já há `X-Frame-Options`, `nosniff` e `Referrer-Policy`) | Pendente: definir a CSP considerando Google Fonts e a API do ViaCEP |
| Média | Sem limite de tentativas no servidor para login, cadastro e recuperação de senha (depende dos limites do Supabase Auth) | Pendente: avaliar Flask-Limiter |
| Média | Cobertura baixa em `routes/account.py` (62%) e `routes/painel.py` (63%): callback de e-mail, nova senha, perfil da loja, upload | Pendente: plano da seção 6 |
| Média | Testes de integração cobrem só visitantes anônimos | Pendente: criar o projeto de homologação e os testes autenticados |
| Baixa | Cache de categorias por processo, sem expiração (muda só com reinício) | Aceitável hoje: categorias mudam raramente |
| Baixa | O Bandit emite um aviso informativo sobre o `nosec` de `routes/account.py`, sem efeito no resultado | Peculiaridade conhecida da ferramenta |
| Info | Branch `jose-mamede` com commit baseado nos templates antigos | Conversar com o autor (seção 12) |

Falsos positivos aceitos, sempre com justificativa no próprio código:

- `core/icons.py`: Bandit B704 / Ruff S704. O `Markup` monta SVG a partir de um dicionário fixo, com classe e rótulo escapados.
- `routes/account.py`: Bandit B105 / Ruff S105. É a mensagem "As senhas não coincidem", não uma senha.
- `scripts/ci/check_secrets.py`: Ruff S603/S607. Chama apenas `git`, com argumentos fixos e sem shell.
- `.gitleaks.toml`: regra `generic-api-key` no histórico do site antigo (arquivos `static/store-*.js`, removidos em 11/2026). Os valores eram nomes de chaves do `localStorage` (`feito-serido.favorites.v1` e similares) e a classe CSS `text-on-surface` (variável `author`, que contém "auth"). As exceções aceitam só esses formatos exatos; a regra continua ativa para todo o resto.
- `RUF001`, `RUF002` e `RUF003` (Ruff), desativadas no projeto: o travessão (–) e o sinal de multiplicação (×) são tipografia intencional dos textos em português.

## 18. Configurações manuais pendentes

Estas configurações dependem do painel do GitHub ou de decisões do time, e não podem ser feitas pelo código.

1. **Settings → Actions → General**
   - *Actions permissions:* "Allow GitHub Actions, and select non-GitHub, actions..." → marque só *Allow actions created by GitHub* (os workflows usam apenas `actions/*`);
   - *Workflow permissions:* **Read repository contents and packages permissions**; desmarque *Allow GitHub Actions to create and approve pull requests*;
   - *Fork pull request workflows:* **Require approval for first-time contributors**.
2. **Settings → Code security** (gratuito em repositório público): ative *Dependency graph*, *Dependabot alerts*, *Dependabot security updates*, *Secret scanning* e **Push protection**, que bloqueia o push de credenciais antes de chegarem ao GitHub. Opcional: *Code scanning → CodeQL → Default setup*.
3. **Proteção de branches:** seção 13.
4. **Ambientes `staging` e `production`:** seção 9, com Required reviewers em produção.
5. **Variável `PRODUCTION_SUPABASE_URL`:** seção 9.
6. **Criar o projeto Supabase de homologação** e aplicar o `supabase/schema.sql`.
7. **Escolher a hospedagem** e implementar os passos Publicar e Rollback (seção 10).
8. **Cada desenvolvedor:** `pip install -r requirements-dev.txt` e `pre-commit install`.
9. **Avisar o time:** depois da proteção de branches, push direto na `main` deixa de funcionar.
